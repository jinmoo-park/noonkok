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
from openai import OpenAI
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

def get_openai_client():
    return OpenAI(
        api_key=os.environ.get("OPENAI_API_KEY")
    )

async def call_openai_with_retry(client, model, messages, max_retries=3, initial_delay=2):
    delay = initial_delay
    
    for attempt in range(max_retries):
        try:
            loop = asyncio.get_event_loop()
            executor = ThreadPoolExecutor(max_workers=1)
            
            def _call():
                return client.chat.completions.create(
                    model=model,
                    messages=messages,
                    response_format={"type": "json_object"}
                )
            
            response = await loop.run_in_executor(executor, _call)
            return response
            
        except Exception as e:
            error_message = str(e)
            is_overload = '503' in error_message or 'overloaded' in error_message.lower() or '429' in error_message
            
            if is_overload and attempt < max_retries - 1:
                wait_time = delay * (2 ** attempt)
                logger.warning(f"OpenAI API overloaded. Retrying in {wait_time}s... ({attempt + 1}/{max_retries})")
                await asyncio.sleep(wait_time)
                continue
            raise
    
    raise Exception("OpenAI API call failed")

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
    darken_alpha = ((1 - heatmap_normalized) * 200).astype(np.uint8)
    darken_layer[:, :, 3] = darken_alpha
    
    darken_img = Image.fromarray(darken_layer, mode="RGBA")
    result_img = Image.alpha_composite(base_img, darken_img)
    
    highlight_layer = np.zeros((height, width, 4), dtype=np.uint8)
    high_attention = heatmap_normalized > 0.4
    highlight_layer[high_attention, 0] = 255
    highlight_layer[high_attention, 1] = 255
    highlight_layer[high_attention, 2] = 150
    highlight_alpha = (heatmap_normalized * 100).astype(np.uint8)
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

async def analyze_chunk(client, chunk_img, chunk_index, chunk_y_offset, chunk_height, total_height):
    """단일 청크 분석"""
    img_buffer = io.BytesIO()
    chunk_img.save(img_buffer, format="JPEG", quality=85)
    img_bytes = img_buffer.getvalue()
    img_base64 = base64.b64encode(img_bytes).decode('utf-8')
    
    chunk_start_ratio = chunk_y_offset / total_height
    chunk_end_ratio = (chunk_y_offset + chunk_height) / total_height
    y_start = int(chunk_start_ratio * 1000)
    y_end = int(chunk_end_ratio * 1000)
    
    analysis_prompt = f"""
이커머스 상세페이지 Eye-Tracking 분석. 한글로 응답하세요.

**핵심 요소만 분석하세요** (일반적인 디자인 요소는 제외):
- 분석할 요소: 메인 헤드라인, 핵심 제품 이미지, 인포그래픽, 임상시험/인증 마크, 주요 텍스트 블록
- 제외할 요소: 일반 설명 텍스트, 장식 요소, 반복 패턴, 작은 아이콘, 배경 그라데이션

**이탈 위험은 심각한 UX 문제만 지적**:
- High: 읽기 불가능한 텍스트, 혼란스러운 레이아웃, 과도한 빈 공간
- Medium: 시선 흐름 단절, 정보 과부하
- Low: 대부분의 정상적인 요소

좌표: 0-1000 정규화 (x: 0=왼쪽, 1000=오른쪽 / y: 이 이미지 내에서 0=위, 1000=아래)
**5~8개의 핵심 포인트만** 찾아주세요.

JSON: {{"points": [{{"x": 500, "y": 100, "score": 0.8, "label": "요소명", "type": "text", "drop_off_risk": "Low", "drop_off_reason": ""}}]}}
"""
    
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_base64}"}},
                {"type": "text", "text": analysis_prompt}
            ]
        }
    ]
    
    response = await call_openai_with_retry(
        client=client,
        model="gpt-5-mini",
        messages=messages,
        max_retries=3,
        initial_delay=2
    )
    
    result_data = extract_json_from_text(response.choices[0].message.content)
    points = result_data.get("points", [])
    
    for pt in points:
        chunk_y = pt.get('y', 0)
        global_y = y_start + (chunk_y / 1000) * (y_end - y_start)
        pt['y'] = int(global_y)
    
    return points

@app.post("/analyze")
async def analyze_image(file: UploadFile = File(...)):
    try:
        client = get_openai_client()
        
        contents = await file.read()
        pil_image = Image.open(io.BytesIO(contents)).convert("RGB")
        
        original_width, original_height = pil_image.size
        logger.info(f"Original image: {original_width}x{original_height}")
        
        target_width = 750
        scale_ratio = target_width / original_width
        target_height = int(original_height * scale_ratio)
        
        resized_image = pil_image.resize((target_width, target_height), Image.LANCZOS)
        
        CHUNK_HEIGHT = 3000
        OVERLAP = 150
        
        if target_height <= CHUNK_HEIGHT:
            chunks = [(resized_image, 0, target_height)]
            logger.info(f"Single chunk: {target_width}x{target_height}")
        else:
            chunks = []
            y = 0
            while y < target_height:
                chunk_end = min(y + CHUNK_HEIGHT, target_height)
                chunk_img = resized_image.crop((0, y, target_width, chunk_end))
                chunks.append((chunk_img, y, chunk_end - y))
                y = chunk_end - OVERLAP if chunk_end < target_height else target_height
            logger.info(f"Split into {len(chunks)} chunks, target: {target_width}x{target_height}")
        
        all_points = []
        for i, (chunk_img, y_offset, chunk_h) in enumerate(chunks):
            logger.info(f"Analyzing chunk {i+1}/{len(chunks)}: y_offset={y_offset}, height={chunk_h}")
            chunk_points = await analyze_chunk(client, chunk_img, i, y_offset, chunk_h, target_height)
            all_points.extend(chunk_points)
            logger.info(f"Chunk {i+1} returned {len(chunk_points)} points")
        
        points = all_points
        analysis = {
            "title": "시선 분석 결과",
            "category": "상세페이지",
            "score": 70,
            "flow_analysis": f"총 {len(chunks)}개 섹션 분석 완료",
            "issues": [],
            "suggestions": []
        }
        
        logger.info("=" * 60)
        logger.info("COORDINATE DEBUG LOG")
        logger.info(f"1. Original image size: {original_width}x{original_height}")
        logger.info(f"2. Target size (750px width): {target_width}x{target_height}")
        logger.info(f"3. Chunks analyzed: {len(chunks)}")
        logger.info(f"4. GPT returned {len(points)} total points")
        
        if len(points) > 0:
            raw_x_values = [pt.get('x', 0) for pt in points]
            raw_y_values = [pt.get('y', 0) for pt in points]
            logger.info(f"5. X range: min={min(raw_x_values)}, max={max(raw_x_values)}")
            logger.info(f"6. Y range: min={min(raw_y_values)}, max={max(raw_y_values)}")
        
        logger.info("=" * 60)
        
        for i, pt in enumerate(points):
            pt['id'] = f"pt_{i}"
            pt['x'] = max(0, min(1000, int(pt.get('x', 0))))
            pt['y'] = max(0, min(1000, int(pt.get('y', 0))))
            pt['px_x'] = int((pt['x'] / 1000) * target_width)
            pt['px_y'] = int((pt['y'] / 1000) * target_height)
            
            if i < 5:
                logger.info(f"Point {i}: norm({pt['x']},{pt['y']}) -> px({pt['px_x']},{pt['px_y']})")
            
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
