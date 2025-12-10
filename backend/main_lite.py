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
from fastapi.responses import JSONResponse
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

def generate_gaussian_kernel(size, sigma):
    x = np.arange(0, size, 1, float)
    y = x[:, np.newaxis]
    x0 = y0 = size // 2
    return np.exp(-((x - x0) ** 2 + (y - y0) ** 2) / (2 * sigma ** 2))

def generate_heatmap_pillow(pil_image, points, image_width, image_height):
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
        heatmap_normalized = heatmap / np.max(heatmap)
    else:
        heatmap_normalized = heatmap
    
    heatmap_normalized = np.power(heatmap_normalized, 1.5)
    
    base_img = pil_image.convert("RGBA")
    base_array = np.array(base_img)
    
    darken_layer = np.zeros((height, width, 4), dtype=np.uint8)
    darken_alpha = ((1 - heatmap_normalized) * 120).astype(np.uint8)
    darken_layer[:, :, 3] = darken_alpha
    
    darken_img = Image.fromarray(darken_layer, mode="RGBA")
    result_img = Image.alpha_composite(base_img, darken_img)
    
    highlight_layer = np.zeros((height, width, 4), dtype=np.uint8)
    high_attention = heatmap_normalized > 0.6
    highlight_layer[high_attention, 0] = 255
    highlight_layer[high_attention, 1] = 255
    highlight_layer[high_attention, 2] = 200
    highlight_alpha = (heatmap_normalized * 60).astype(np.uint8)
    highlight_alpha[~high_attention] = 0
    highlight_layer[:, :, 3] = highlight_alpha
    
    highlight_img = Image.fromarray(highlight_layer, mode="RGBA")
    result_img = Image.alpha_composite(result_img, highlight_img)
    
    heatmap_img = result_img.convert("RGB")
    draw = ImageDraw.Draw(heatmap_img)
    
    CIRCLE_RADIUS = 20
    
    pixel_points = []
    for pt in points:
        px = int((pt['x'] / 1000) * width)
        py = int((pt['y'] / 1000) * height)
        px = max(CIRCLE_RADIUS, min(width - CIRCLE_RADIUS, px))
        py = max(CIRCLE_RADIUS, min(height - CIRCLE_RADIUS, py))
        pixel_points.append((px, py))
    
    for i in range(len(pixel_points) - 1):
        start = pixel_points[i]
        end = pixel_points[i + 1]
        next_pt = points[i + 1]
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
        pt = points[i]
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
    
    return heatmap_img

@app.get("/health")
async def health_check():
    return {"status": "ok"}

@app.post("/analyze")
async def analyze_image(file: UploadFile = File(...)):
    try:
        client = get_gemini_client()
        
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
        
        analysis_prompt = f"""
당신은 이커머스 상세페이지 Eye-Tracking 전문가입니다.
이미지 크기: {api_width}px (가로) × {api_height}px (세로)

**중요: 모든 출력은 반드시 한글로 작성하세요.**

**작업: 실제 사용자 시선 흐름 분석**

1. **시선 패턴 분석**: 웹페이지에서 사용자의 시선은 일직선으로 움직이지 않습니다.
   - F패턴: 상단 가로 → 아래로 이동 → 다시 가로 스캔
   - Z패턴: 좌상단 → 우상단 → 대각선 → 좌하단 → 우하단
   - 지그재그: 좌우로 번갈아가며 내려감
   
2. **좌표 반환 규칙 (0-1000 정규화)**:
   - x: 0 = 왼쪽 끝, 500 = 중앙, 1000 = 오른쪽 끝
   - y: 0 = 위쪽 끝, 1000 = 아래쪽 끝
   - **중요**: x 좌표는 실제 요소의 위치에 따라 다양하게 분포해야 합니다 (왼쪽 정렬=100~300, 중앙=400~600, 오른쪽=700~900)

3. **집중도 점수 (score) 엄격한 기준**:
   - 0.8-1.0: 상위 10% - 대형 헤드라인, 핵심 CTA 버튼, 강렬한 시각 요소만
   - 0.5-0.79: 상위 40% - 주요 텍스트, 제품 이미지, 가격 정보
   - 0.2-0.49: 일반적인 콘텐츠, 보조 텍스트, 부수적 이미지
   - 0.0-0.19: 집중도 낮음 - 빈 공간, 반복 패턴, 읽기 어려운 작은 텍스트
   
4. **이탈 위험도 엄격한 기준**:
   - High (최대 20%): 심각한 UX 문제 - 읽기 불가능한 텍스트, 혼란스러운 레이아웃, 신뢰 저하 요소, 과도한 빈 공간
   - Medium (약 30%): 개선 필요 - 가독성 문제, 집중 분산, 약한 시각적 계층
   - Low (약 50%): 양호 - 자연스러운 흐름, 명확한 정보 전달

5. **필수**: 최소 25개 이상의 포인트를 실제 시각 요소 위치에 정확히 배치하세요.

JSON 응답:
{{
    "points": [
        {{
            "x": 150,
            "y": 50,
            "score": 0.85,
            "label": "브랜드 로고",
            "type": "image",
            "drop_off_risk": "Low",
            "drop_off_reason": ""
        }},
        {{
            "x": 500,
            "y": 120,
            "score": 0.95,
            "label": "메인 헤드라인",
            "type": "text",
            "drop_off_risk": "Low",
            "drop_off_reason": ""
        }},
        {{
            "x": 800,
            "y": 200,
            "score": 0.4,
            "label": "서브 텍스트",
            "type": "text",
            "drop_off_risk": "Medium",
            "drop_off_reason": "작은 폰트 크기로 가독성 저하"
        }}
    ],
    "analysis": {{
        "title": "분석 제목",
        "category": "카테고리",
        "score": 65,
        "flow_analysis": "시선 흐름 분석 (F패턴/Z패턴 등 언급)",
        "issues": ["구체적 문제점1", "구체적 문제점2"],
        "suggestions": ["개선안1", "개선안2"]
    }}
}}
"""
        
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
        
        result_data = extract_json_from_text(response.text)
        points = result_data.get("points", [])
        analysis = result_data.get("analysis", {})
        
        logger.info("=" * 60)
        logger.info("COORDINATE DEBUG LOG")
        logger.info(f"1. Original image size: {original_width}x{original_height}")
        logger.info(f"2. Target size (750px width): {target_width}x{target_height}")
        logger.info(f"3. API image size (sent to Gemini): {api_width}x{api_height}")
        logger.info(f"4. Gemini returned {len(points)} points")
        
        if len(points) > 0:
            raw_x_values = [pt.get('x', 0) for pt in points]
            raw_y_values = [pt.get('y', 0) for pt in points]
            logger.info(f"5. Raw X range: min={min(raw_x_values)}, max={max(raw_x_values)}")
            logger.info(f"6. Raw Y range: min={min(raw_y_values)}, max={max(raw_y_values)}")
            
            max_x = max(raw_x_values) if raw_x_values else 0
            max_y = max(raw_y_values) if raw_y_values else 0
            
            if max_x > 1000 or max_y > 1000:
                logger.info(f"7. Detected PIXEL coordinates (max > 1000), converting from API size")
                coord_base = "pixel"
            elif max_x <= 1 and max_y <= 1:
                logger.info(f"7. Detected 0-1 NORMALIZED coordinates, converting")
                coord_base = "normalized_01"
            else:
                logger.info(f"7. Detected 0-1000 NORMALIZED coordinates (expected)")
                coord_base = "normalized_1000"
        else:
            coord_base = "normalized_1000"
        
        logger.info("=" * 60)
        
        for i, pt in enumerate(points):
            pt['id'] = f"pt_{i}"
            raw_x = pt.get('x', 0)
            raw_y = pt.get('y', 0)
            
            if coord_base == "pixel":
                norm_x = (raw_x / api_width) * 1000
                norm_y = (raw_y / api_height) * 1000
            elif coord_base == "normalized_01":
                norm_x = raw_x * 1000
                norm_y = raw_y * 1000
            else:
                norm_x = raw_x
                norm_y = raw_y
            
            pt['x'] = max(0, min(1000, int(norm_x)))
            pt['y'] = max(0, min(1000, int(norm_y)))
            pt['px_x'] = int((pt['x'] / 1000) * target_width)
            pt['px_y'] = int((pt['y'] / 1000) * target_height)
            
            if 'score' not in pt:
                pt['score'] = 0.5
            if 'drop_off_risk' not in pt:
                pt['drop_off_risk'] = 'Low'
        
        if len(points) > 0:
            sorted_indices = sorted(range(len(points)), key=lambda i: points[i].get('score', 0), reverse=True)
            n = len(points)
            
            for rank, idx in enumerate(sorted_indices):
                percentile = rank / n
                if percentile < 0.10:
                    new_score = 0.80 + (1 - percentile / 0.10) * 0.15
                elif percentile < 0.40:
                    new_score = 0.50 + (1 - (percentile - 0.10) / 0.30) * 0.29
                elif percentile < 0.70:
                    new_score = 0.20 + (1 - (percentile - 0.40) / 0.30) * 0.29
                else:
                    new_score = 0.05 + (1 - (percentile - 0.70) / 0.30) * 0.14
                points[idx]['score'] = max(0.05, min(0.95, new_score))
            
            high_points = [pt for pt in points if pt.get('drop_off_risk') == 'High']
            high_points.sort(key=lambda p: p['score'], reverse=True)
            
            max_high = max(1, int(n * 0.20))
            for i, pt in enumerate(high_points):
                if i >= max_high:
                    pt['drop_off_risk'] = 'Medium'
            
            medium_points = [pt for pt in points if pt.get('drop_off_risk') == 'Medium']
            max_medium = max(1, int(n * 0.35))
            if len(medium_points) > max_medium:
                medium_points.sort(key=lambda p: p['score'], reverse=True)
                for i, pt in enumerate(medium_points):
                    if i >= max_medium:
                        pt['drop_off_risk'] = 'Low'
        
        heatmap_img = generate_heatmap_pillow(
            resized_image, points, target_width, target_height
        )
        
        heatmap_buffer = io.BytesIO()
        heatmap_img.save(heatmap_buffer, format="PNG")
        heatmap_base64 = base64.b64encode(heatmap_buffer.getvalue()).decode()
        
        result = {
            "heatmap_image": f"data:image/png;base64,{heatmap_base64}",
            "saliency_points": points,
            "analysis": analysis,
            "image_width": target_width,
            "image_height": target_height
        }
        
        return JSONResponse(content=result)
        
    except Exception as e:
        logger.error(f"Analysis error: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)
