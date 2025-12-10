import os
import io
import json
import numpy as np
import base64
import traceback
import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from PIL import Image, ImageDraw, ImageFont
from google import genai
from google.genai import types
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_gemini_client():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        logger.warning("GEMINI_API_KEY not found in env.")
    return genai.Client(api_key=api_key)

async def call_gemini_with_retry(client, model, contents, config, max_retries=3, initial_delay=2):
    delay = initial_delay
    
    for attempt in range(max_retries):
        try:
            loop = asyncio.get_event_loop()
            executor = ThreadPoolExecutor(max_workers=1)
            
            def _call():
                return client.models.generate_content(
                    model=model,
                    contents=contents,
                    config=config
                )
            
            response = await loop.run_in_executor(executor, _call)
            return response
            
        except Exception as e:
            error_message = str(e)
            is_overload = '503' in error_message or 'overloaded' in error_message.lower()
            
            if is_overload and attempt < max_retries - 1:
                wait_time = delay * (2 ** attempt)
                logger.warning(f"Gemini API overloaded. Retrying in {wait_time}s... ({attempt + 1}/{max_retries})")
                await asyncio.sleep(wait_time)
                continue
            raise
    
    raise Exception("Gemini API call failed")

def extract_json_from_text(text):
    try:
        if '```json' in text:
            start = text.find('```json') + 7
            end = text.find('```', start)
            text = text[start:end].strip()
        elif '```' in text:
            start = text.find('```') + 3
            end = text.find('```', start)
            text = text[start:end].strip()
        return json.loads(text)
    except:
        return {}

def send_progress(step: str, progress: int):
    return f"data: {json.dumps({'step': step, 'progress': progress})}\n\n"

def generate_gaussian_kernel(size, sigma):
    x = np.arange(0, size, 1, float)
    y = x[:, np.newaxis]
    x0 = y0 = size // 2
    return np.exp(-((x - x0) ** 2 + (y - y0) ** 2) / (2 * sigma ** 2))

def generate_heatmap_pillow(pil_image, points, image_width, image_height):
    """
    Pillow + NumPy로 히트맵 생성 (OpenCV 없이)
    points: 0-1000 정규화된 좌표
    """
    img_array = np.array(pil_image.convert("RGB"))
    height, width = img_array.shape[:2]
    
    heatmap = np.zeros((height, width), dtype=np.float32)
    sigma = max(width, height) * 0.04
    kernel_size = int(sigma * 6) | 1
    kernel = generate_gaussian_kernel(kernel_size, sigma)
    
    for pt in points:
        x = int((pt['x'] / 1000) * width)
        y = int((pt['y'] / 1000) * height)
        score = pt.get('score', 1.0)
        
        if 0 <= x < width and 0 <= y < height:
            kh, kw = kernel.shape
            x1 = max(0, x - kw // 2)
            y1 = max(0, y - kh // 2)
            x2 = min(width, x + kw // 2 + 1)
            y2 = min(height, y + kh // 2 + 1)
            
            kx1 = kw // 2 - (x - x1)
            ky1 = kh // 2 - (y - y1)
            kx2 = kx1 + (x2 - x1)
            ky2 = ky1 + (y2 - y1)
            
            heatmap[y1:y2, x1:x2] += kernel[ky1:ky2, kx1:kx2] * score
    
    if np.max(heatmap) > 0:
        heatmap /= np.max(heatmap)
    
    heatmap = np.power(heatmap, 2)
    heatmap_uint8 = (heatmap * 255).astype(np.uint8)
    
    stepped = np.zeros_like(heatmap_uint8)
    stepped[heatmap_uint8 < 50] = 0
    stepped[(heatmap_uint8 >= 50) & (heatmap_uint8 < 180)] = 100
    stepped[heatmap_uint8 >= 180] = 255
    
    heatmap_rgb = np.stack([stepped, stepped, stepped], axis=-1)
    heatmap_img = Image.fromarray(heatmap_rgb, mode="RGB")
    draw = ImageDraw.Draw(heatmap_img)
    
    CIRCLE_RADIUS = 20
    MARGIN = 10
    
    filtered_points = []
    pixel_points = []
    
    for pt in points:
        px = int((pt['x'] / 1000) * width)
        py = int((pt['y'] / 1000) * height)
        
        if MARGIN <= px <= width - MARGIN and MARGIN <= py <= height - MARGIN:
            filtered_points.append(pt)
            pixel_points.append((px, py))
    
    for i in range(len(pixel_points) - 1):
        start = pixel_points[i]
        end = pixel_points[i + 1]
        next_pt = filtered_points[i + 1]
        risk = next_pt.get('drop_off_risk', 'Low')
        
        if risk == 'High':
            color = (255, 0, 0)
        elif risk == 'Medium':
            color = (255, 200, 0)
        else:
            color = (0, 200, 0)
        
        draw.line([start, end], fill=(0, 0, 0), width=6)
        draw.line([start, end], fill=color, width=3)
    
    for i, (px, py) in enumerate(pixel_points):
        pt = filtered_points[i]
        risk = pt.get('drop_off_risk', 'Low')
        
        if risk == 'High':
            fill = (255, 0, 0)
            text_color = (255, 255, 255)
        elif risk == 'Medium':
            fill = (255, 200, 0)
            text_color = (0, 0, 0)
        else:
            fill = (0, 200, 0)
            text_color = (255, 255, 255)
        
        draw.ellipse(
            [px - CIRCLE_RADIUS, py - CIRCLE_RADIUS,
             px + CIRCLE_RADIUS, py + CIRCLE_RADIUS],
            fill=(0, 0, 0)
        )
        draw.ellipse(
            [px - CIRCLE_RADIUS + 3, py - CIRCLE_RADIUS + 3,
             px + CIRCLE_RADIUS - 3, py + CIRCLE_RADIUS - 3],
            fill=fill
        )
        
        text = str(i + 1)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 14)
        except:
            font = ImageFont.load_default()
        
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.text((px - tw // 2, py - th // 2), text, fill=text_color, font=font)
    
    return heatmap_img, filtered_points

@app.get("/health")
async def health_check():
    return {"status": "ok"}

@app.post("/analyze")
async def analyze_image(file: UploadFile = File(...)):
    async def generate():
        try:
            client = get_gemini_client()
            
            yield send_progress("모델 로딩 중", 5)
            contents = await file.read()
            pil_image = Image.open(io.BytesIO(contents)).convert("RGB")
            
            original_width, original_height = pil_image.size
            logger.info(f"Original image: {original_width}x{original_height}")
            
            target_width = 750
            scale_ratio = target_width / original_width
            target_height = int(original_height * scale_ratio)
            
            MAX_HEIGHT = 4000
            if target_height > MAX_HEIGHT:
                api_scale = MAX_HEIGHT / target_height
                api_width = int(target_width * api_scale)
                api_height = MAX_HEIGHT
            else:
                api_width = target_width
                api_height = target_height
            
            resized_image = pil_image.resize((target_width, target_height), Image.LANCZOS)
            api_image = pil_image.resize((api_width, api_height), Image.LANCZOS)
            
            img_buffer = io.BytesIO()
            api_image.save(img_buffer, format="JPEG", quality=85)
            img_bytes = img_buffer.getvalue()
            
            logger.info(f"Resized: {target_width}x{target_height}, API: {api_width}x{api_height}, Size: {len(img_bytes)/1024:.1f}KB")
            
            yield send_progress("이미지 분할 처리 중", 20)
            
            analysis_prompt = f"""
당신은 이커머스 상세페이지 UX/UI 전문가입니다.
이미지 크기: {api_width}px (가로) × {api_height}px (세로)

**중요: 모든 출력은 반드시 한글로 작성하세요.**

**작업: 시선 분석 및 이탈 위험 평가**

고객의 시선이 머무는 모든 요소를 위에서 아래로 순서대로 찾으세요.
- 최소 30개 이상의 포인트를 찾아주세요.
- 텍스트, 이미지, 아이콘, 배지 등 모든 시각 요소를 포함하세요.

**좌표는 0-1000 범위로 정규화하여 반환하세요.**
- x: 0 = 왼쪽 끝, 1000 = 오른쪽 끝
- y: 0 = 위쪽 끝, 1000 = 아래쪽 끝

**이탈 위험도 기준:**
- High: 핵심 정보가 불명확하거나 신뢰를 해치는 요소
- Medium: 가독성에 약간의 문제가 있거나 집중도가 분산됨
- Low: 자연스럽게 스크롤하며 넘어가는 일반적인 콘텐츠

JSON 응답:
{{
    "points": [
        {{
            "x": 500,
            "y": 50,
            "score": 0.9,
            "label": "메인 카피",
            "type": "text",
            "drop_off_risk": "Low",
            "drop_off_reason": ""
        }}
    ],
    "analysis": {{
        "title": "분석 제목",
        "category": "카테고리",
        "score": 75,
        "flow_analysis": "시선 흐름 분석 내용",
        "issues": ["문제점1", "문제점2"],
        "suggestions": ["개선안1", "개선안2"]
    }}
}}
"""
            
            yield send_progress("이미지 요소 인식 중", 40)
            
            response = await call_gemini_with_retry(
                client=client,
                model="gemini-2.5-flash",
                contents=[
                    types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"),
                    analysis_prompt
                ],
                config=types.GenerateContentConfig(
                    temperature=0.0,
                    response_mime_type="application/json"
                ),
                max_retries=3,
                initial_delay=2
            )
            
            yield send_progress("AI 시선 분석 중", 70)
            
            result_data = extract_json_from_text(response.text)
            points = result_data.get("points", [])
            analysis = result_data.get("analysis", {})
            
            logger.info(f"Gemini returned {len(points)} points")
            
            for pt in points:
                pt['x'] = max(0, min(1000, int(pt.get('x', 0))))
                pt['y'] = max(0, min(1000, int(pt.get('y', 0))))
                if 'score' not in pt:
                    pt['score'] = 0.5
                if 'drop_off_risk' not in pt:
                    pt['drop_off_risk'] = 'Low'
            
            yield send_progress("결과 리포트 생성 중", 85)
            
            heatmap_img, filtered_points = generate_heatmap_pillow(
                resized_image, points, target_width, target_height
            )
            
            heatmap_buffer = io.BytesIO()
            heatmap_img.save(heatmap_buffer, format="PNG")
            heatmap_base64 = base64.b64encode(heatmap_buffer.getvalue()).decode()
            
            yield send_progress("완료", 100)
            
            result = {
                "heatmap_image": heatmap_base64,
                "saliency_points": filtered_points,
                "analysis": analysis,
                "image_width": target_width,
                "image_height": target_height
            }
            
            yield f"data: {json.dumps({'result': result})}\n\n"
            
        except Exception as e:
            logger.error(f"Analysis error: {e}")
            traceback.print_exc()
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
    
    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Transfer-Encoding": "chunked",
        }
    )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)
