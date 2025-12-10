import os
import io
import json
import cv2
import numpy as np
import base64
import traceback
import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from PIL import Image
from google import genai
from google.genai import types
from dotenv import load_dotenv
import easyocr
from scipy.spatial import cKDTree

# 환경 변수 로드
load_dotenv()

# EasyOCR의 로그 레벨을 WARNING으로 설정하여 진행률 메시지 숨기기
logging.getLogger('easyocr').setLevel(logging.WARNING)

app = FastAPI()

# CORS 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Gemini 클라이언트
def get_gemini_client():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("Warning: GEMINI_API_KEY not found in env.")
    return genai.Client(api_key=api_key)

# 요청 간 최소 간격 관리 (전역 변수)
_last_gemini_request_time = 0
MIN_REQUEST_INTERVAL = 1.0  # 최소 1초 간격

# Gemini API 재시도 로직 (exponential backoff)
async def call_gemini_with_retry(client, model, contents, config, max_retries=3, initial_delay=2):
    """
    Gemini API 호출을 재시도 로직과 함께 실행
    503 오류(과부하) 발생 시 exponential backoff로 재시도
    요청 간 최소 간격을 유지하여 rate limit 방지
    """
    global _last_gemini_request_time
    delay = initial_delay
    
    for attempt in range(max_retries):
        try:
            # 마지막 요청으로부터 최소 간격 유지
            current_time = time.time()
            elapsed = current_time - _last_gemini_request_time
            if elapsed < MIN_REQUEST_INTERVAL:
                wait_before_request = MIN_REQUEST_INTERVAL - elapsed
                print(f"⏳ 요청 간격 유지: {wait_before_request:.2f}초 대기...")
                await asyncio.sleep(wait_before_request)
            
            _last_gemini_request_time = time.time()
            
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
            error_type = type(e).__name__
            
            # ServerError의 경우 status_code 확인
            status_code = None
            if hasattr(e, 'status_code'):
                status_code = e.status_code
            elif hasattr(e, 'code'):
                status_code = e.code
            
            # 에러 메시지에서 503 추출 시도
            if status_code is None:
                if '503' in error_message:
                    status_code = 503
            
            # 503 오류 또는 과부하 메시지인 경우 재시도
            is_overload_error = (
                status_code == 503 or
                '503' in error_message or 
                'overloaded' in error_message.lower() or 
                'UNAVAILABLE' in error_message.upper() or
                'ServerError' in error_type or
                '503 UNAVAILABLE' in error_message
            )
            
            print(f"🔍 에러 감지: type={error_type}, status_code={status_code}, message={error_message[:200]}, is_overload={is_overload_error}")
            
            if is_overload_error:
                if attempt < max_retries - 1:
                    # 재시도 간격을 더 길게: 5초 → 10초 → 20초
                    wait_time = delay * (2 ** attempt) * 2.5
                    print(f"⚠️ Gemini API 과부하 (503). {wait_time:.1f}초 후 재시도... (시도 {attempt + 1}/{max_retries})")
                    await asyncio.sleep(wait_time)
                    continue
                else:
                    print(f"❌ Gemini API 재시도 실패 ({max_retries}회 시도)")
                    raise Exception(f"Gemini API가 과부하 상태입니다. 잠시 후 다시 시도해주세요. (오류: {error_message})")
            else:
                # 503이 아닌 다른 오류는 재시도하지 않고 즉시 실패
                print(f"❌ Gemini API 오류 (재시도 불가): {error_message}")
                raise
    
    raise Exception("Gemini API 호출 실패")

# Global OCR 모델 캐시
_ocr_model = None

def get_cached_ocr_model():
    """
    EasyOCR 모델 초기화 (한국어 + 영어)
    """
    global _ocr_model
    if _ocr_model is None:
        try:
            print("EasyOCR 모델 로딩 시작...")
            _ocr_model = easyocr.Reader(
                ['ko', 'en'],
                gpu=True,  # GPU 사용 가능하면 True, 아니면 False
                verbose=False  # 진행률 로그 출력 비활성화
            )
            print("EasyOCR 모델 로딩 완료")
        except Exception as e:
            print(f"GPU 모델 로딩 실패, CPU로 재시도: {e}")
            _ocr_model = easyocr.Reader(
                ['ko', 'en'], 
                gpu=False,
                verbose=False  # 진행률 로그 출력 비활성화
            )
            
    return _ocr_model

def extract_text_boxes_from_chunk(image_chunk_np):
    """
    청크 OCR 수행 (EasyOCR)
    """
    try:
        ocr = get_cached_ocr_model()
        
        # EasyOCR은 RGB 이미지를 직접 받음
        # readtext 파라미터 설정
        result = ocr.readtext(
            image_chunk_np,
            text_threshold=0.5,
            low_text=0.3,
            link_threshold=0.2,
            mag_ratio=1.5
        )
        
        if not result:
            return []
        
        boxes = []
        for detection in result:
            # EasyOCR 결과 형식: (bbox, text, confidence)
            coords = detection[0]  # [[x1,y1], [x2,y2], [x3,y3], [x4,y4]]
            text = detection[1]
            confidence = detection[2]
            
            xs = [p[0] for p in coords]
            ys = [p[1] for p in coords]
            
            box = {
                'xmin': int(min(xs)),
                'xmax': int(max(xs)),
                'ymin': int(min(ys)),
                'ymax': int(max(ys)),
                'text': text,
                'confidence': confidence
            }
            boxes.append(box)
        
        return boxes
    except Exception as e:
        print(f"OCR 수행 중 에러: {e}")
        return []

def process_ocr_with_chunking(image_np, chunk_height=2500, overlap=0):
    """
    긴 이미지를 청크로 나눠서 OCR 수행
    """
    height, width = image_np.shape[:2]
    
    # 이미지가 chunk_height보다 작으면 그냥 처리
    if height <= chunk_height:
        return extract_text_boxes_from_chunk(image_np)
    
    chunks = []
    y_start = 0
    
    while y_start < height:
        y_end = min(y_start + chunk_height, height)
        chunk = image_np[y_start:y_end, :]
        chunks.append((chunk, y_start))
        if y_end >= height:
            break
        y_start = y_end - overlap if overlap > 0 else y_end
    
    print(f"EasyOCR: Total {len(chunks)} chunks, processing first and last only...")
    
    # 첫 번째와 마지막 청크만 처리
    all_boxes = []
    
    if chunks:
        # 첫 번째 청크
        first_chunk, first_y_offset = chunks[0]
        first_boxes = extract_text_boxes_from_chunk(first_chunk)
        for box in first_boxes:
            box['ymin'] += first_y_offset
            box['ymax'] += first_y_offset
        all_boxes.extend(first_boxes)
        print(f"  First chunk (y={first_y_offset}-{first_y_offset+first_chunk.shape[0]}): {len(first_boxes)} text boxes detected")
    
    if len(chunks) > 1:
        # 마지막 청크 (첫 번째와 다른 경우에만 처리)
        last_chunk, last_y_offset = chunks[-1]
        last_chunk_height = last_chunk.shape[0]
        
        # 마지막 청크가 첫 번째 청크와 겹치지 않고, 최소 크기를 만족하는지 확인
        if last_y_offset > first_y_offset + first_chunk.shape[0] and last_chunk_height >= 100:
            last_boxes = extract_text_boxes_from_chunk(last_chunk)
            for box in last_boxes:
                box['ymin'] += last_y_offset
                box['ymax'] += last_y_offset
            all_boxes.extend(last_boxes)
            print(f"  Last chunk (y={last_y_offset}-{last_y_offset+last_chunk_height}): {len(last_boxes)} text boxes detected")
        else:
            print(f"  Last chunk skipped: offset={last_y_offset}, height={last_chunk_height}, first_end={first_y_offset+first_chunk.shape[0]}")
    
    return all_boxes

def remove_duplicate_ocr_boxes(boxes, overlap_threshold=20):
    """
    중복된 OCR 박스 제거
    """
    if not boxes:
        return boxes
    
    filtered = []
    for box in boxes:
        is_duplicate = False
        for existing in filtered:
            # Y 좌표가 비슷하고 텍스트가 같으면 중복으로 간주
            y_overlap = min(box['ymax'], existing['ymax']) - max(box['ymin'], existing['ymin'])
            if y_overlap > overlap_threshold and box['text'] == existing['text']:
                is_duplicate = True
                break
        if not is_duplicate:
            filtered.append(box)
    
    return filtered

def validate_and_correct_coordinates(elem, image_width, image_height):
    """
    좌표가 이미지 범위 내에 있는지 검증하고 보정
    """
    if 'box_2d' not in elem:
        return elem
    
    box = elem['box_2d']
    if len(box) != 4:
        return elem
    
    ymin, xmin, ymax, xmax = box
    
    # 범위 검증 및 보정
    ymin = max(0, min(ymin, image_height - 1))
    xmin = max(0, min(xmin, image_width - 1))
    ymax = max(ymin + 1, min(ymax, image_height))
    xmax = max(xmin + 1, min(xmax, image_width))
    
    elem['box_2d'] = [ymin, xmin, ymax, xmax]
    return elem

def match_gemini_text_coordinates(text_elements_a, text_elements_d):
    """
    1단계 텍스트 요소(a)와 2단계 텍스트 요소(d)를 매칭
    """
    if not text_elements_a or not text_elements_d:
        return {}
    
    # KDTree를 위한 좌표 배열 생성 (a 기준)
    a_coords = []
    a_indices = []
    for i, elem in enumerate(text_elements_a):
        if 'x' in elem and 'y' in elem:
            a_coords.append([elem['x'], elem['y']])
            a_indices.append(i)
    
    if not a_coords:
        return {}
    
    tree = cKDTree(a_coords)
    matched = {}
    
    for d_elem in text_elements_d:
        if 'box_2d' in d_elem:
            box = d_elem['box_2d']
            d_x = int((box[1] + box[3]) / 2)
            d_y = int((box[0] + box[2]) / 2)
            
            # 가장 가까운 a 요소 찾기
            dist, idx = tree.query([d_x, d_y])
            
            # 거리가 100px 이내이고 라벨이 비슷하면 매칭
            if dist < 100:
                a_idx = a_indices[idx]
                a_elem = text_elements_a[a_idx]
                if 'label' in d_elem and 'label' in a_elem:
                    # 라벨 유사도 체크 (간단한 문자열 포함 체크)
                    d_label = d_elem['label'].lower()
                    a_label = a_elem['label'].lower()
                    if d_label in a_label or a_label in d_label:
                        matched[a_idx] = {
                            'a_x': a_elem['x'],
                            'a_y': a_elem['y'],
                            'd_x': d_x,
                            'd_y': d_y
                        }
    
    return matched

def correct_all_elements_coordinates(all_elements, text_elements_a):
    """
    2단계 요소들의 좌표를 1단계 텍스트 좌표와 Y축 기준으로 매칭하여 보정
    첫 번째와 마지막 요소를 매칭하여 스케일과 오프셋을 계산하고 모든 요소에 적용
    """
    if not all_elements or not text_elements_a:
        return all_elements
    
    # 1단계 텍스트 좌표의 Y 범위
    a_y_coords = []
    for elem in text_elements_a:
        if 'y' in elem:
            a_y_coords.append(elem['y'])
    
    if not a_y_coords:
        return all_elements
    
    a_y_min = min(a_y_coords)
    a_y_max = max(a_y_coords)
    a_y_range = a_y_max - a_y_min
    
    # 2단계 요소 좌표의 Y 범위
    d_y_coords = []
    for elem in all_elements:
        if 'box_2d' in elem:
            box = elem['box_2d']
            d_y_coords.append(box[0])  # ymin
            d_y_coords.append(box[2])  # ymax
    
    if not d_y_coords:
        return all_elements
    
    d_y_min = min(d_y_coords)
    d_y_max = max(d_y_coords)
    d_y_range = d_y_max - d_y_min
    
    # 범위가 0이면 보정 불가
    if d_y_range == 0:
        return all_elements
    
    # 스케일과 오프셋 계산 (2단계 좌표를 1단계 좌표계로 변환)
    scale = a_y_range / d_y_range if d_y_range > 0 else 1.0
    offset = a_y_min - (d_y_min * scale)
    
    print(f"2단계 요소 좌표 보정: 1단계 범위={a_y_min}-{a_y_max}px, 2단계 범위={d_y_min}-{d_y_max}px")
    print(f"  보정 계수: scale={scale:.4f}, offset={offset:.1f}px")
    
    # 모든 요소에 스케일과 오프셋 적용
    corrected = []
    for elem in all_elements:
        if 'box_2d' in elem:
            box = elem['box_2d']
            # Y 좌표에 스케일과 오프셋 적용
            box[0] = int(box[0] * scale + offset)  # ymin
            box[2] = int(box[2] * scale + offset)  # ymax
        
        corrected.append(elem)
    
    return corrected

def correct_text_coordinates(all_elements, matched_coords):
    """
    2단계 요소들의 텍스트 좌표를 1단계 텍스트 좌표에 맞춰 보정 (개별 매칭)
    """
    if not matched_coords:
        return all_elements
    
    corrected = []
    for elem in all_elements:
        if elem.get('type') == 'text' and 'box_2d' in elem:
            box = elem['box_2d']
            d_x = int((box[1] + box[3]) / 2)
            d_y = int((box[0] + box[2]) / 2)
            
            # 매칭된 좌표 찾기
            for a_idx, match in matched_coords.items():
                if abs(d_x - match['d_x']) < 50 and abs(d_y - match['d_y']) < 50:
                    # 1단계 좌표로 보정
                    offset_x = match['a_x'] - match['d_x']
                    offset_y = match['a_y'] - match['d_y']
                    
                    box[1] += offset_x  # xmin
                    box[3] += offset_x  # xmax
                    box[0] += offset_y  # ymin
                    box[2] += offset_y  # ymax
                    break
        
        corrected.append(elem)
    
    return corrected

def match_gemini_to_ocr(gemini_elements, ocr_boxes):
    """
    Gemini 요소와 OCR 박스를 매칭하여 좌표 보정
    """
    if not gemini_elements or not ocr_boxes:
        return []
    
    # 텍스트 요소만 필터링
    gemini_text = [e for e in gemini_elements if e.get('type') == 'text']
    if not gemini_text:
        return gemini_elements
    
    # KDTree를 위한 OCR 좌표 배열
    ocr_coords = []
    ocr_indices = []
    for i, box in enumerate(ocr_boxes):
        center_x = (box['xmin'] + box['xmax']) // 2
        center_y = (box['ymin'] + box['ymax']) // 2
        ocr_coords.append([center_x, center_y])
        ocr_indices.append(i)
    
    if not ocr_coords:
        return gemini_elements
    
    tree = cKDTree(ocr_coords)
    matches = []
    
    for gemini_elem in gemini_text:
        if 'x' in gemini_elem and 'y' in gemini_elem:
            g_x = gemini_elem['x']
            g_y = gemini_elem['y']
            
            # 가장 가까운 OCR 박스 찾기
            dist, idx = tree.query([g_x, g_y])
            
            if dist < 100:  # 100px 이내
                ocr_box = ocr_boxes[ocr_indices[idx]]
                matches.append({
                    'gemini': gemini_elem,
                    'ocr': ocr_box,
                    'distance': dist
                })
    
    return matches

def calculate_coordinate_scale(gemini_elements, ocr_boxes, image_width, image_height):
    """
    Gemini 좌표와 OCR 좌표를 비교하여 스케일 보정 계수 계산
    """
    matches = match_gemini_to_ocr(gemini_elements, ocr_boxes)
    
    if len(matches) < 3:
        print(f"매칭된 요소가 {len(matches)}개로 부족합니다. 기본 스케일 사용.")
        return 1.0, 0.0
    
    # Y 좌표 기준으로 정렬
    matches.sort(key=lambda m: m['gemini']['y'])
    
    # 첫 번째와 마지막 매칭 사용
    first_match = matches[0]
    last_match = matches[-1]
    
    gemini_first_y = first_match['gemini']['y']
    ocr_first_y = (first_match['ocr']['ymin'] + first_match['ocr']['ymax']) // 2
    
    gemini_last_y = last_match['gemini']['y']
    ocr_last_y = (last_match['ocr']['ymin'] + last_match['ocr']['ymax']) // 2
    
    gemini_range = gemini_last_y - gemini_first_y
    ocr_range = ocr_last_y - ocr_first_y
    
    if gemini_range == 0:
        print("Gemini 범위가 0입니다. 기본 스케일 사용.")
        return 1.0, 0.0
    
    scale = ocr_range / gemini_range
    offset = ocr_first_y - (gemini_first_y * scale)
    
    print(f"매칭 기반 좌표계 스케일 보정:")
    print(f"  매칭된 쌍: {len(matches)}개")
    print(f"  첫 매칭: Gemini Y={gemini_first_y}px → OCR Y={ocr_first_y}px")
    print(f"  끝 매칭: Gemini Y={gemini_last_y}px → OCR Y={ocr_last_y}px")
    print(f"  Gemini 범위={gemini_range:.1f}px, OCR 범위={ocr_range:.1f}px")
    print(f"  보정 계수: scale={scale:.4f}, offset={offset:.1f}px")
    
    # 스케일이 비정상적으로 크거나 작으면 기본값 사용
    if scale < 0.5 or scale > 2.0:
        print(f"  경고: 스케일({scale:.4f})이 비정상적입니다. 기본값 사용.")
        return 1.0, 0.0
    
    # 여러 매칭의 평균 스케일 계산 (더 정확함)
    scales = []
    for i in range(len(matches) - 1):
        for j in range(i + 1, len(matches)):
            g1_y = matches[i]['gemini']['y']
            g2_y = matches[j]['gemini']['y']
            o1_y = (matches[i]['ocr']['ymin'] + matches[i]['ocr']['ymax']) // 2
            o2_y = (matches[j]['ocr']['ymin'] + matches[j]['ocr']['ymax']) // 2
            
            g_range = abs(g2_y - g1_y)
            o_range = abs(o2_y - o1_y)
            
            if g_range > 0:
                s = o_range / g_range
                if 0.5 <= s <= 2.0:
                    scales.append(s)
    
    if scales:
        avg_scale = sum(scales) / len(scales)
        if abs(scale - avg_scale) > 0.2:
            print(f"  경고: 첫/끝 기반 스케일({scale:.4f})과 평균 스케일({avg_scale:.4f}) 차이가 큼")
            scale = avg_scale
    
    return scale, offset

def refine_coordinates(gemini_elements, ocr_boxes, image_height, image_width, use_scale=None, use_offset=None):
    """
    스케일 보정 계수를 적용하여 좌표 보정
    use_scale, use_offset이 제공되면 그것을 사용하고, 아니면 OCR과 매칭하여 계산
    """
    # 먼저 x, y 좌표를 설정 (calculate_coordinate_scale에서 필요)
    for elem in gemini_elements:
        if 'box_2d' in elem and ('x' not in elem or 'y' not in elem):
            box = elem['box_2d']
            elem['x'] = int((box[1] + box[3]) / 2)
            elem['y'] = int((box[0] + box[2]) / 2)
    
    if use_scale is not None and use_offset is not None:
        # 제공된 스케일과 오프셋 사용
        scale = use_scale
        offset = use_offset
        print(f"최종 스케일 보정: 제공된 스케일 사용 (scale={scale:.4f}, offset={offset:.1f}px)")
    else:
        # OCR과 매칭하여 스케일 계산
        scale, offset = calculate_coordinate_scale(gemini_elements, ocr_boxes, image_width, image_height)
    
    # 디버깅: 스케일 보정 전 좌표 확인
    if gemini_elements:
        y_coords_before = []
        for elem in gemini_elements:
            if 'box_2d' in elem:
                box = elem['box_2d']
                y_coords_before.append(box[0])  # ymin
                y_coords_before.append(box[2])  # ymax
        if y_coords_before:
            max_y_before = max(y_coords_before)
            min_y_before = min(y_coords_before)
            print(f"스케일 보정 전 좌표 범위: y_min={min_y_before}px, y_max={max_y_before}px")
    
    refined = []
    for elem in gemini_elements:
        if 'box_2d' in elem:
            box = elem['box_2d']
            # Y 좌표에 스케일 적용
            box[0] = int(box[0] * scale + offset)  # ymin
            box[2] = int(box[2] * scale + offset)  # ymax
        
        # 중심 좌표 재계산 (스케일 적용 후)
        if 'box_2d' in elem:
            box = elem['box_2d']
            elem['x'] = int((box[1] + box[3]) / 2)
            elem['y'] = int((box[0] + box[2]) / 2)
        
        # 좌표 검증 및 보정
        elem = validate_and_correct_coordinates(elem, image_width, image_height)
        refined.append(elem)
    
    # 디버깅: 스케일 보정 후 좌표 확인
    if refined:
        y_coords_after = []
        for elem in refined:
            if 'box_2d' in elem:
                box = elem['box_2d']
                y_coords_after.append(box[0])  # ymin
                y_coords_after.append(box[2])  # ymax
        if y_coords_after:
            max_y_after = max(y_coords_after)
            min_y_after = min(y_coords_after)
            print(f"스케일 보정 후 좌표 범위: y_min={min_y_after}px, y_max={max_y_after}px")
    
    return refined

def remove_duplicate_points(points, distance_threshold=50, label_similarity=True):
    """
    중복된 포인트 제거
    """
    if not points:
        return points
    
    filtered = []
    for point in points:
        is_duplicate = False
        for existing in filtered:
            if 'x' in point and 'y' in point and 'x' in existing and 'y' in existing:
                dist = np.sqrt((point['x'] - existing['x'])**2 + (point['y'] - existing['y'])**2)
                if dist < distance_threshold:
                    if not label_similarity or point.get('label') == existing.get('label'):
                        is_duplicate = True
                        break
        if not is_duplicate:
            filtered.append(point)
    
    return filtered

def ensure_minimum_points(points, min_points=50, image_width=750, image_height=1000, ocr_boxes=None):
    """
    최소 포인트 수 보장 (현재는 중복 제거만 수행)
    """
    points = remove_duplicate_points(points, distance_threshold=50)
    print(f"최종 포인트 수: {len(points)}개 (중복 제거 후, 보간 없음)")
    return points

def generate_heatmap_from_points(image_bgr, points):
    """
    Generates a Semantic Heatmap from Gemini Points with EXTREME CONTRAST.
    Includes arrows and numbered circles for scanpath visualization.
    """
    height, width = image_bgr.shape[:2]
    
    # 1. Generate Semantic Heatmap (Gaussian Blobs)
    semantic_heatmap = np.zeros((height, width), dtype=np.float32)
    
    # Sigma: Controls the spread of attention blobs
    sigma = max(width, height) * 0.04
    
    xx, yy = np.meshgrid(np.arange(width), np.arange(height))
    
    # Create a base mask for Gemini points
    for pt in points:
        x = int((pt['x'] / 1000) * width)
        y = int((pt['y'] / 1000) * height)
        score = pt.get('score', 1.0)
        
        if 0 <= x < width and 0 <= y < height:
            # Gaussian blob
            gaussian = np.exp(-((xx - x)**2 + (yy - y)**2) / (2 * sigma**2))
            semantic_heatmap += gaussian * score

    # Normalize Semantic Map (0-1)
    if np.max(semantic_heatmap) > 0:
        semantic_heatmap /= np.max(semantic_heatmap)
        
    # 2. Apply Contrast (Power Law)
    # Suppress low values, boost high values
    semantic_heatmap = cv2.pow(semantic_heatmap, 2)

    # 3. Convert to uint8 (0-255)
    heatmap_uint8 = (semantic_heatmap * 255).astype(np.uint8)
    
    # 4. Apply EXTREME CONTRAST Stepped Effect (Grayscale)
    stepped_heatmap = np.zeros_like(heatmap_uint8)
    
    # Level 1: Low Attention -> Black (0)
    stepped_heatmap[heatmap_uint8 < 50] = 0  
    
    # Level 2: Medium Attention -> Dark Gray (100)
    stepped_heatmap[(heatmap_uint8 >= 50) & (heatmap_uint8 < 180)] = 100
    
    # Level 3: High Attention -> Pure White (255)
    stepped_heatmap[heatmap_uint8 >= 180] = 255
    
    # Convert grayscale to BGR for overlay
    heatmap_color = cv2.cvtColor(stepped_heatmap, cv2.COLOR_GRAY2BGR)
    
    # Find contours for the "Hot" region (High Attention)
    contours, _ = cv2.findContours((heatmap_uint8 >= 180).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(heatmap_color, contours, -1, (255, 255, 255), 2)  # White border
    
    # 5. Filter points and Draw Scanpath
    CIRCLE_RADIUS = 20
    MARGIN = 10
    
    filtered_points = []
    pixel_points = []
    
    for pt in points:
        px = int((pt['x'] / 1000) * width)
        py = int((pt['y'] / 1000) * height)
        
        if px >= MARGIN and px <= width - MARGIN and py >= MARGIN and py <= height - MARGIN:
            filtered_points.append(pt)
            pixel_points.append((px, py))
    
    # Draw Scanpath Lines (Arrows)
    for i in range(len(pixel_points) - 1):
        start_pt = pixel_points[i]
        end_pt = pixel_points[i+1]
        next_point_data = filtered_points[i+1]
        risk = next_point_data.get('drop_off_risk', 'Low')
        
        if risk == 'High': 
            color = (0, 0, 255)  # Red
        elif risk == 'Medium': 
            color = (0, 200, 255)  # Orange
        else: 
            color = (0, 200, 0)  # Green
            
        cv2.arrowedLine(heatmap_color, start_pt, end_pt, (0, 0, 0), 6, tipLength=0.06)
        cv2.arrowedLine(heatmap_color, start_pt, end_pt, color, 3, tipLength=0.06)
    
    # Draw Numbered Circles
    for i, (px, py) in enumerate(pixel_points):
        point_data = filtered_points[i]
        risk = point_data.get('drop_off_risk', 'Low')
        
        if risk == 'High':
            fill_color = (0, 0, 255)  # Red
            text_color = (255, 255, 255)  # White
        elif risk == 'Medium':
            fill_color = (0, 200, 255)  # Orange
            text_color = (0, 0, 0)  # Black
        else:
            fill_color = (0, 200, 0)  # Green
            text_color = (255, 255, 255)  # White
            
        cv2.circle(heatmap_color, (px, py), CIRCLE_RADIUS, (0,0,0), -1)
        cv2.circle(heatmap_color, (px, py), CIRCLE_RADIUS - 3, fill_color, -1)
        
        text = str(i + 1)
        font = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = 0.6
        thickness = 2
        text_size = cv2.getTextSize(text, font, font_scale, thickness)[0]
        text_x = px - text_size[0] // 2
        text_y = py + text_size[1] // 2
        cv2.putText(heatmap_color, text, (text_x, text_y), font, font_scale, text_color, thickness)

    return heatmap_color, filtered_points

def extract_json_from_text(text):
    """
    텍스트에서 JSON 추출
    """
    try:
        # JSON 코드 블록 찾기
        if '```json' in text:
            start = text.find('```json') + 7
            end = text.find('```', start)
            text = text[start:end].strip()
        elif '```' in text:
            start = text.find('```') + 3
            end = text.find('```', start)
            text = text[start:end].strip()
        
        return json.loads(text)
    except Exception:
        return {}

def send_progress(step: str, progress: int):
    """SSE 형식으로 진행 상태 전송"""
    return f"data: {json.dumps({'step': step, 'progress': progress})}\n\n"

@app.post("/analyze")
async def analyze_image(file: UploadFile = File(...)):
    async def generate():
        try:
            client = get_gemini_client()
            
            # 1. 이미지 로드 및 전처리
            yield send_progress("모델 로딩 중", 5)
            contents = await file.read()
            pil_image = Image.open(io.BytesIO(contents)).convert("RGB")
            image_np = np.array(pil_image)
            
            # 원본 크기 저장
            original_height, original_width = image_np.shape[:2]
            
            # 리사이징 (Frontend 표시용 너비 750px 고정, 높이 최대 4000px 제한)
            target_width = 750
            scale_ratio = target_width / original_width
            target_height = int(original_height * scale_ratio)
            
            # Gemini API 요청 크기 제한을 위해 높이 제한 (최대 4000px)
            # 이렇게 하면 이미지 크기가 약 3MB 이하로 유지됨
            MAX_HEIGHT_FOR_API = 4000
            if target_height > MAX_HEIGHT_FOR_API:
                api_scale = MAX_HEIGHT_FOR_API / target_height
                api_width = int(target_width * api_scale)
                api_height = MAX_HEIGHT_FOR_API
                print(f"⚠️ 이미지가 너무 큼. API 전송용으로 추가 리사이징: {target_width}x{target_height} → {api_width}x{api_height}")
            else:
                api_width = target_width
                api_height = target_height
            
            print(f"이미지 전처리: {original_width}x{original_height} → {target_width}x{target_height} (API 전송: {api_width}x{api_height})")
            
            yield send_progress("이미지 분할 처리 중", 5)
            
            # OpenCV 포맷 (BGR) 변환 및 리사이징
            image_bgr = cv2.cvtColor(image_np, cv2.COLOR_RGB2BGR)
            resized_image_bgr = cv2.resize(image_bgr, (target_width, target_height))
            # OCR 및 히트맵용 Numpy (RGB)
            resized_image_np = cv2.cvtColor(resized_image_bgr, cv2.COLOR_BGR2RGB)
            
            # Gemini API 전송용 이미지 (더 작은 크기로 리사이징)
            api_image_bgr = cv2.resize(image_bgr, (api_width, api_height))
            
            # Gemini 전송용 바이트 변환 (JPEG로 압축하여 크기 감소)
            encode_params = [cv2.IMWRITE_JPEG_QUALITY, 85]  # JPEG 품질 85%
            is_success, buffer = cv2.imencode(".jpg", api_image_bgr, encode_params)
            if not is_success:
                # JPEG 실패 시 PNG로 대체
                is_success, buffer = cv2.imencode(".png", api_image_bgr)
                img_bytes = buffer.tobytes()
                print(f"⚠️ JPEG 인코딩 실패, PNG 사용. 크기: {len(img_bytes)/1024/1024:.2f} MB")
            else:
                img_bytes = buffer.tobytes()
                print(f"✅ JPEG 인코딩 성공. 크기: {len(img_bytes)/1024/1024:.2f} MB")
            
            # 2. 2단계 프로세스: 텍스트만 먼저 찾아 스케일 보정 계수 계산
            print("=== 1단계: 텍스트 요소만 찾아 스케일 보정 계수 계산 ===")
            
            # 1단계 프롬프트: 텍스트만 찾기
            # 주의: API에는 작은 이미지를 전송하지만, 좌표는 원본 크기(target_width x target_height) 기준으로 반환해야 함
            text_only_prompt = f"""
당신은 이커머스 상세페이지 전문가입니다.
이미지 크기: {api_width}px (가로) × {api_height}px (세로)
**중요**: 이 이미지는 원본의 {api_width/target_width:.2f}배로 축소된 버전입니다.
좌표는 원본 크기({target_width}px × {target_height}px) 기준으로 반환해야 합니다.

**중요: 모든 출력은 반드시 한글로 작성하세요. 영문, 영어, 또는 다른 언어를 사용하지 마세요.**

**1단계 작업: 텍스트 요소만 찾기**

이미지에 포함된 **모든 텍스트 요소**를 위에서 아래로 순서대로 찾으세요.
- 메인 카피, 헤드라인, 제품명, 서브헤드라인, 본문 텍스트 등 모든 텍스트를 빠뜨리지 마세요.
- 각 텍스트 라인을 개별적으로 감지하세요.
- 텍스트가 아닌 요소(이미지, 아이콘 등)는 제외하세요.
- 각 텍스트의 **정확한 픽셀 좌표(box_2d)**를 반환하세요.
- **label 필드는 반드시 한글로 작성하세요.** 예: "메인 카피", "제품명", "가격 정보" 등

좌표 형식: [ymin, xmin, ymax, xmax] (픽셀 단위, 0부터 시작)
- ymin: 0 ~ {target_height}, xmin: 0 ~ {target_width}
- ymax: ymin ~ {target_height}, xmax: xmin ~ {target_width}

JSON 응답 형식:
{{
    "points": [
        {{ "type": "text", "label": "메인 카피", "box_2d": [100, 50, 150, 400] }},
        {{ "type": "text", "label": "제품명", "box_2d": [200, 100, 250, 500] }}
    ]
}}
            """
            
            # OCR 처리 (비동기)
            loop = asyncio.get_event_loop()
            executor = ThreadPoolExecutor(max_workers=2)
            
            async def run_ocr():
                def _ocr():
                    return process_ocr_with_chunking(resized_image_np, chunk_height=2500, overlap=0)
                return await loop.run_in_executor(executor, _ocr)
            
            # 1단계: 텍스트만 찾기 + OCR 병렬 실행
            async def call_gemini_text_only():
                return await call_gemini_with_retry(
                    client=client,
                    model="gemini-3-pro-preview",
                    contents=[
                        types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg" if img_bytes[:2] == b'\xff\xd8' else "image/png"),
                        text_only_prompt
                    ],
                    config=types.GenerateContentConfig(
                        temperature=0.0,
                        response_mime_type="application/json"
                    ),
                    max_retries=3,
                    initial_delay=2
                )
            
            yield send_progress("이미지 요소 인식 중", 50)
            print("1단계: Gemini 텍스트 감지 및 OCR 텍스트 추출 시작 (병렬 처리)...")
            yield send_progress("이미지 요소 인식 중", 55)
            
            try:
                text_response, ocr_boxes = await asyncio.gather(
                    call_gemini_text_only(),
                    run_ocr()
                )
                yield send_progress("이미지 요소 인식 중", 70)
            except Exception as e:
                print(f"1단계 처리 중 오류: {e}")
                traceback.print_exc()
                raise
            
            text_result_data = extract_json_from_text(text_response.text)
            gemini_text_elements = text_result_data.get("points", [])
            
            print(f"1단계 완료: Gemini 텍스트 {len(gemini_text_elements)}개, OCR 텍스트 {len(ocr_boxes)}개")
            yield send_progress("이미지 요소 인식 중", 75)
            
            # API 이미지 크기에서 받은 좌표를 원본 크기로 변환
            if api_width != target_width or api_height != target_height:
                scale_x = target_width / api_width
                scale_y = target_height / api_height
                print(f"좌표 변환: API 이미지({api_width}x{api_height}) → 원본({target_width}x{target_height}), scale=({scale_x:.3f}, {scale_y:.3f})")
            else:
                scale_x = 1.0
                scale_y = 1.0
            
            # 1단계에서 텍스트 좌표 추출 및 변환
            for elem in gemini_text_elements:
                if 'box_2d' in elem:
                    box = elem['box_2d']
                    # API 이미지 좌표를 원본 크기로 변환
                    if api_width != target_width or api_height != target_height:
                        box[0] = int(box[0] * scale_y)  # ymin
                        box[1] = int(box[1] * scale_x)  # xmin
                        box[2] = int(box[2] * scale_y)  # ymax
                        box[3] = int(box[3] * scale_x)  # xmax
                    elem['x'] = int((box[1] + box[3]) / 2)
                    elem['y'] = int((box[0] + box[2]) / 2)
            
            # 3. a와 b의 동일성 검증 후 스케일 보정 계수(c) 산출
            print("=== 스케일 보정 계수 계산 ===")
            yield send_progress("이미지 요소 인식 중", 80)
            step1_scale, step1_offset = calculate_coordinate_scale(gemini_text_elements, ocr_boxes, target_width, target_height)
            
            # 4. 2단계: 모든 요소(텍스트+디자인) 찾기
            print("=== 2단계: 모든 요소(텍스트+디자인) 찾기 ===")
            yield send_progress("이미지 요소 인식 중", 85)
            
            all_elements_prompt = f"""
당신은 이커머스 상세페이지 UX/UI 전문가이자 심리학자입니다.
이미지 크기: {api_width}px (가로) × {api_height}px (세로)
**중요**: 이 이미지는 원본의 {api_width/target_width:.2f}배로 축소된 버전입니다.
좌표는 원본 크기({target_width}px × {target_height}px) 기준으로 반환해야 합니다.

**중요: 모든 출력은 반드시 한글로 작성하세요. 영문, 영어, 또는 다른 언어를 사용하지 마세요.**
- label, drop_off_reason, issues, suggestions 등 모든 텍스트 필드는 한글로만 작성하세요.
- 예: "Product Name" ❌ → "제품명" ✅
- 예: "Price" ❌ → "가격 정보" ✅
- 예: "Main Image" ❌ → "메인 이미지" ✅

**2단계 작업: 모든 요소 찾기 및 심층 분석**

고객의 시선이 머무는 **모든 요소**를 위에서 아래로 순서대로 찾으세요.
- **반드시 최소 50개 이상의 포인트를 찾아야 합니다.** 이는 필수입니다.
- 텍스트, 이미지, 아이콘, 배지, 인포그래픽 등 모든 시각 요소를 빠뜨리지 마세요.
- 각 텍스트 라인, 각 이미지, 각 그래픽 요소를 개별적으로 감지하세요.
- 중복되거나 의미없는 포인트는 제외하되, 실제로 존재하는 모든 요소는 포함하세요.

각 요소의 **정확한 픽셀 좌표(box_2d)**를 반환하세요.
- box_2d 형식: [ymin, xmin, ymax, xmax] (픽셀 단위, 0부터 시작)
- ymin: 0 ~ {target_height}, xmin: 0 ~ {target_width}
- ymax: ymin ~ {target_height}, xmax: xmin ~ {target_width}

**이탈 위험도(drop_off_risk) 분석 - 맥락적이고 깊은 이해 필요:**

이탈 위험도는 단순히 요소의 중요도가 아니라, **고객이 해당 지점에서 실제로 페이지를 떠날 가능성**을 의미합니다.

**이탈 위험도 판단 기준:**

1. **High (높음)**: 고객이 이 지점에서 실제로 구매를 포기하고 페이지를 떠날 가능성이 높음
   - 핵심 정보(제품명, 주요 혜택, 가격 등)가 불명확하거나 이해하기 어려움
   - 신뢰를 해치는 요소 (과장된 표현, 불일치한 정보, 저해상도 이미지)
   - 심각한 가독성 문제 (폰트가 지나치게 작아 읽을 수 없을 정도, 대비 부족으로 텍스트가 보이지 않음)
   - 혼란을 야기하는 요소 (모순된 정보, 복잡한 설명으로 이해 불가)
   - **주의**: 이 상세페이지는 이미지로 노출되므로, 폰트가 지나치게 작지 않은 한 모바일 환경에서의 줄바꿈이나 사이즈는 가독성에 큰 저해가 되지 않습니다. 일반적인 폰트 크기(12px 이상)라면 모바일 환경을 이유로 이탈 위험을 높게 판단하지 마세요.

2. **Medium (중간)**: 일부 고객이 이탈할 수 있지만, 대부분은 계속 스크롤할 가능성
   - 가독성에 약간의 문제가 있지만 읽을 수는 있음
   - 정보가 많아 집중도가 분산되지만 핵심은 전달됨
   - 디자인이 다소 아쉽지만 기능적으로는 문제없음

3. **Low (낮음)**: 이탈 가능성이 거의 없음
   - 고객이 자연스럽게 스크롤하며 넘어가는 일반적인 콘텐츠
   - 단순히 스크롤만 내리는 구간 (예: 제품 이미지, 일반적인 설명 텍스트)
   - 중요하지 않지만 문제가 없는 요소
   - **주의**: 히트맵에서 밝게 표현되는 요소(집중도 높음)라도, 단순히 스크롤만 내리는 구간이면 이탈 위험은 낮음

**이탈 위험도와 집중도(score)의 차이:**
- 집중도(score)가 높다 = 고객이 그 부분을 주의 깊게 봄
- 이탈 위험이 높다 = 고객이 그 부분에서 구매를 포기하고 떠날 가능성
- 예: 제품 이미지를 자세히 보는 것은 집중도가 높지만, 이탈 위험은 낮을 수 있음
- 예: 단순히 스크롤만 내리는 구간은 집중도가 낮을 수 있지만, 이탈 위험도 낮음

**이탈 이유(drop_off_reason) 작성 가이드:**
- 이탈 위험이 "High" 또는 "Medium"인 경우에만 구체적인 이유를 작성하세요.
- 단순한 설명이 아닌, **고객이 왜 이 지점에서 이탈할 수 있는지 심리적, UX적 맥락을 포함**하여 설명하세요.
- **절대 언급하지 말 것:**
  - ❌ "페이지가 길다", "스크롤이 길다", "스크롤 피로도", "페이지 길이가 14,000px 이상", "모바일 환경에서 스크롤 피로도가 높음" 등 페이지 길이/스크롤 관련 언급 금지
  - ❌ "정보가 많다", "내용이 길다" 등 단순한 길이 관련 언급 금지
  - ❌ "모바일 환경에서 가독성이 낮음", "모바일에서 폰트가 작아 보임", "모바일 화면에서 줄바꿈이 많음" 등 모바일 환경 관련 일반적인 언급 금지
- **중요**: 이 상세페이지는 이미지로 노출되므로, 폰트가 지나치게 작지 않은 한(일반적으로 12px 이상) 모바일 환경에서의 줄바꿈이나 사이즈는 가독성에 큰 저해가 되지 않습니다. 모바일 환경을 이유로 이탈 위험을 판단하지 마세요.
- 예시:
  - ❌ 나쁜 예: "폰트 작음", "길다", "페이지가 길어서 스크롤 피로도가 높음", "모바일에서 가독성이 낮음", "모바일 화면에서 줄바꿈이 많아 가독성이 떨어짐"
  - ✅ 좋은 예: "본문 텍스트의 폰트 크기가 10px 이하로 지나치게 작아 제품 정보를 제대로 파악하지 못하고 이탈할 가능성이 높음"
  - ✅ 좋은 예: "기술적 용어가 과도하게 사용되어 일반 소비자가 이해하기 어려워 신뢰도가 떨어지고 구매 의욕이 저하될 수 있음"
- 이탈 위험이 "Low"이면 drop_off_reason은 빈 문자열("")로 설정하세요.

**전체 페이지 분석 (analysis):**

이미지 전체를 종합적으로 분석하여 **구매 전환을 방해하는 핵심 문제점**과 **실행 가능한 구체적인 개선 제안**을 제시하세요.

**문제점(issues) 작성 가이드:**
- **절대 언급하지 말 것:**
  - ❌ "페이지가 길다", "페이지 길이가 14,000px 이상", "스크롤이 길다", "스크롤 피로도가 높음", "모바일 환경에서 스크롤 피로도가 높음" 등 페이지 길이/스크롤 관련 언급 완전 금지
  - ❌ "정보가 많다", "내용이 길다" 등 단순한 길이 관련 언급 금지
  - ❌ "구매 버튼이 없다", "CTA가 없다", "구매 전환 버튼이 부족하다" 등 CTA/구매 버튼 관련 언급 완전 금지
- 이커머스 상세페이지는 긴 구조가 일반적이며, 이것 자체는 문제가 아닙니다. 페이지 길이나 스크롤 관련 문제는 언급하지 마세요.
- CTA(구매 버튼)나 가격 정보는 이커머스 플랫폼에 별도로 있으며, 이미지 내에 없어도 문제가 아닙니다. 또한 페이지 중간에 CTA를 배치할 수 없는 구조이므로 CTA 관련 문제점을 언급하지 마세요.
- **실제로 구매 전환을 방해하는 구체적인 문제**를 찾으세요:
  - 가독성 문제 (폰트가 지나치게 작음(10px 이하), 색상 대비 부족, 줄 간격 문제) - 단, 일반적인 폰트 크기(12px 이상)라면 모바일 환경을 이유로 문제로 판단하지 마세요
  - 정보 구조 문제 (핵심 정보가 묻힘, 정보 우선순위 불명확)
  - 신뢰도 문제 (과장된 표현, 불일치한 정보)
  - 사용자 경험 문제 (복잡한 설명, 이해하기 어려운 용어)
  - **주의**: 이 상세페이지는 이미지로 노출되므로, 폰트가 지나치게 작지 않은 한 모바일 환경에서의 줄바꿈이나 사이즈는 가독성에 큰 저해가 되지 않습니다.

**개선 제안(suggestions) 작성 가이드:**
- 추상적이거나 당연한 제안은 하지 마세요.
- **절대 언급하지 말 것:**
  - ❌ "페이지 길이 단축", "스크롤 길이 단축", "페이지를 짧게 만들기", "스크롤 피로도 감소" 등 페이지 길이/스크롤 관련 제안 완전 금지
  - ❌ "정보 간소화", "내용 줄이기" 등 단순한 길이 관련 제안 금지
  - ❌ "CTA 추가", "구매 버튼 추가", "페이지 중간마다 구매 버튼 배치", "Sticky CTA 배치", "구매 전환을 유도하기 위한 CTA 추가", "긴 호흡 중에도 구매 전환을 유도하기 위해 CTA 배치" 등 CTA/구매 버튼 관련 제안 완전 금지
- **중요**: 페이지 중간에 CTA나 구매 버튼을 배치할 수 없는 구조입니다. 따라서 CTA 관련 제안은 절대 하지 마세요.
- **실행 가능하고 구체적인 개선 방안**을 제시하세요:
  - ❌ 나쁜 예: "페이지 길이 단축", "정보 간소화", "CTA 추가", "스크롤을 줄이기", "페이지 중간마다 구매 버튼 배치", "Sticky CTA 추가", "모바일 환경을 고려한 폰트 크기 조정", "모바일에서 가독성을 높이기 위한 줄바꿈 조정"
  - ✅ 좋은 예: "전성분 리스트를 접기/펴기 형태로 변경하여 관심 있는 고객만 상세 정보를 확인할 수 있도록 개선"
  - ✅ 좋은 예: "그래프 및 다이어그램의 텍스트 크기를 최소 12px로 확대하여 가독성 향상"
  - ✅ 좋은 예: "핵심 혜택(할인율, 무료배송 등)을 상단에 시각적으로 강조하여 첫 화면에서 즉시 인지할 수 있도록 배치"
  - **주의**: 이 상세페이지는 이미지로 노출되므로, 모바일 환경을 고려한 폰트 크기나 줄바꿈 조정은 일반적으로 필요하지 않습니다. 폰트가 지나치게 작지 않은 한(10px 이하) 모바일 환경 관련 개선 제안을 하지 마세요.
- 각 제안은 **왜 필요한지, 어떻게 개선할 수 있는지**를 구체적으로 설명하세요.

JSON 응답 형식 (모든 텍스트는 한글로 작성):
{{
    "points": [
        {{
            "type": "text",
            "label": "상품명",
            "score": 0.9,
            "box_2d": [100, 50, 150, 400],
            "drop_off_risk": "High",
            "drop_off_reason": "폰트 크기가 11px로 모바일에서 가독성이 매우 낮아 제품명을 제대로 인지하지 못하고 이탈할 가능성이 높음"
        }},
        {{
            "type": "image",
            "label": "제품 이미지",
            "score": 0.95,
            "box_2d": [200, 100, 600, 650],
            "drop_off_risk": "Low",
            "drop_off_reason": ""
        }}
    ],
    "analysis": {{
        "title": "상품명",
        "score": 85,
        "issues": [
            "본문 텍스트의 폰트 크기가 모바일 가독성 기준(최소 14px)에 미달하여 정보 전달력이 저하됨",
            "핵심 혜택 정보가 중간 부분에 배치되어 첫 화면에서 즉시 인지하기 어려움"
        ],
        "suggestions": [
            "본문 텍스트 폰트 크기를 최소 14px로 확대하고, 줄 간격을 1.6 이상으로 설정하여 모바일 가독성 향상",
            "핵심 혜택(할인율, 무료배송 등)을 상단 영역에 시각적 배지 형태로 강조하여 첫 화면 노출 시 즉시 인지 가능하도록 개선",
            "기술적 용어가 많은 설명 부분에 '쉽게 이해하기' 섹션을 추가하여 일반 소비자도 이해할 수 있도록 보완"
        ]
    }}
}}

**반드시 모든 label, drop_off_reason, issues, suggestions 필드를 한글로만 작성하세요.**

**반드시 최소 50개 이상의 포인트를 반환하세요.**
            """
            
            # 2단계: 모든 요소 찾기
            async def call_gemini_all_elements():
                return await call_gemini_with_retry(
                    client=client,
                    model="gemini-3-pro-preview",
                    contents=[
                        types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg" if img_bytes[:2] == b'\xff\xd8' else "image/png"),
                        all_elements_prompt
                    ],
                    config=types.GenerateContentConfig(
                        temperature=0.0,
                        response_mime_type="application/json"
                    ),
                    max_retries=3,
                    initial_delay=2
                )
            
            yield send_progress("AI 시선 분석 중", 85)
            print("2단계: Gemini 모든 요소 감지 시작...")
            # 중간 진행 상황 전송 (Gemini API 호출 중)
            yield send_progress("AI 시선 분석 중", 88)
            
            try:
                all_response = await call_gemini_all_elements()
                yield send_progress("AI 시선 분석 중", 92)
            except Exception as e:
                print(f"2단계 Gemini API 호출 중 오류: {e}")
                traceback.print_exc()
                raise
            
            all_result_data = extract_json_from_text(all_response.text)
            gemini_all_elements = all_result_data.get("points", [])
            analysis_result = all_result_data.get("analysis", {})
            
            print(f"2단계 완료: Gemini {len(gemini_all_elements)}개 요소 발견")
            
            # API 이미지 좌표를 원본 크기로 변환 (2단계)
            for elem in gemini_all_elements:
                if 'box_2d' in elem:
                    box = elem['box_2d']
                    # API 이미지 좌표를 원본 크기로 변환
                    if api_width != target_width or api_height != target_height:
                        box[0] = int(box[0] * scale_y)  # ymin
                        box[1] = int(box[1] * scale_x)  # xmin
                        box[2] = int(box[2] * scale_y)  # ymax
                        box[3] = int(box[3] * scale_x)  # xmax
            
            # 디버깅: 2단계 요소들의 원본 좌표 확인
            if gemini_all_elements:
                y_coords = []
                for elem in gemini_all_elements:
                    if 'box_2d' in elem:
                        box = elem['box_2d']
                        y_coords.append(box[0])  # ymin
                        y_coords.append(box[2])  # ymax
                if y_coords:
                    max_y = max(y_coords)
                    min_y = min(y_coords)
                    print(f"2단계 요소 원본 좌표 범위: y_min={min_y}px, y_max={max_y}px")
            
            # 5. d의 텍스트 좌표와 a의 텍스트 좌표를 매칭하여 d를 a에 맞춰 보정
            print("=== 모든 요소 좌표 보정 (Y축 기준) ===")
            
            # 2단계 요소들의 좌표를 1단계 텍스트 좌표와 Y축 기준으로 매칭하여 보정
            corrected_elements = correct_all_elements_coordinates(gemini_all_elements, gemini_text_elements)
            
            # 디버깅: 보정 후 좌표 확인
            if corrected_elements:
                y_coords_after = []
                for elem in corrected_elements:
                    if 'box_2d' in elem:
                        box = elem['box_2d']
                        y_coords_after.append(box[0])  # ymin
                        y_coords_after.append(box[2])  # ymax
                if y_coords_after:
                    max_y_after = max(y_coords_after)
                    min_y_after = min(y_coords_after)
                    print(f"Y축 기준 보정 후 좌표 범위: y_min={min_y_after}px, y_max={max_y_after}px")
            
            # 추가: 개별 텍스트 좌표 미세 조정 (선택적)
            print("=== 텍스트 좌표 미세 조정 ===")
            gemini_all_text = [e for e in corrected_elements if e.get('type') == 'text']
            matched_text_coords = match_gemini_text_coordinates(gemini_text_elements, gemini_all_text)
            corrected_elements = correct_text_coordinates(corrected_elements, matched_text_coords)
            print(f"텍스트 미세 조정 완료: {len(matched_text_coords)}개 텍스트 매칭")
            
            # 6. 스케일 보정 계수(c)에 따라 모든 요소 보정
            # 1단계에서 계산한 스케일을 사용 (더 정확함)
            print("=== 최종 스케일 보정 적용 ===")
            refined_points = refine_coordinates(corrected_elements, ocr_boxes, target_height, target_width, 
                                                 use_scale=step1_scale, use_offset=step1_offset)
            # Y 좌표 순으로 정렬 (위에서 아래로 흐름)
            refined_points.sort(key=lambda p: p['y'])
            
            # 5. 중복 제거 (보간 로직 완전 제거)
            refined_points = ensure_minimum_points(
                refined_points, 
                min_points=0,  # 보간 없으므로 사용 안함
                image_width=target_width, 
                image_height=target_height,
                ocr_boxes=None  # 보간 없으므로 불필요
            )
            
            # 6. 히트맵 생성
            # 히트맵 함수는 정규화된(0-1000) 좌표를 원하므로 변환
            heatmap_points = []
            for pt in refined_points:
                pt_copy = pt.copy()
                # x, y가 이미 픽셀 좌표이므로 정규화
                if 'x' in pt and 'y' in pt:
                    pt_copy['x'] = int(pt['x'] * 1000 / target_width)
                    pt_copy['y'] = int(pt['y'] * 1000 / target_height)
                elif 'box_2d' in pt:
                    # box_2d에서 중심 좌표 계산
                    box = pt['box_2d']
                    center_x = (box[1] + box[3]) / 2
                    center_y = (box[0] + box[2]) / 2
                    pt_copy['x'] = int(center_x * 1000 / target_width)
                    pt_copy['y'] = int(center_y * 1000 / target_height)
                heatmap_points.append(pt_copy)
            
            # 디버깅: 마지막 포인트 좌표 확인
            if heatmap_points:
                last_pt = heatmap_points[-1]
                print(f"히트맵 생성 전 마지막 포인트: 정규화된 y={last_pt.get('y')}, 원본 픽셀 y={refined_points[-1].get('y') if 'y' in refined_points[-1] else 'N/A'}")
            
            actual_height, actual_width = resized_image_bgr.shape[:2]
            print(f"히트맵 생성: 이미지 크기 {actual_width}x{actual_height}, target_height={target_height}")
            
            try:
                heatmap_bgr, final_points = generate_heatmap_from_points(resized_image_bgr, heatmap_points)
                print(f"히트맵 생성 완료: {len(final_points)}개 포인트")
                
                # 히트맵 포인트 리스트 메모리 해제 (더 이상 필요 없음)
                del heatmap_points
            except Exception as e:
                print(f"히트맵 생성 중 오류: {e}")
                traceback.print_exc()
                yield f"data: {json.dumps({'step': '오류', 'progress': 0, 'error': f'히트맵 생성 중 오류: {str(e)}'})}\n\n"
                raise
            
            # 디버깅: 최종 포인트 좌표 확인
            if final_points:
                last_final_pt = final_points[-1]
                print(f"히트맵 생성 후 마지막 포인트: 정규화된 y={last_final_pt.get('y')}")
            
            # 7. 결과 이미지 합성
            print("결과 이미지 합성 시작...")
            yield send_progress("결과 리포트 생성 중", 95)
            
            try:
                overlay = cv2.addWeighted(resized_image_bgr, 0.4, heatmap_bgr, 0.6, 0)
                print("이미지 오버레이 완료")
                
                # 히트맵 이미지 메모리 해제 (더 이상 필요 없음)
                del heatmap_bgr
                
                # 이미지가 너무 크면 추가 리사이징 (최대 높이 6000px로 제한)
                MAX_HEIGHT = 6000
                if overlay.shape[0] > MAX_HEIGHT:
                    scale = MAX_HEIGHT / overlay.shape[0]
                    new_width = int(overlay.shape[1] * scale)
                    new_height = MAX_HEIGHT
                    overlay = cv2.resize(overlay, (new_width, new_height))
                    print(f"이미지 추가 리사이징: {overlay.shape[1]}x{overlay.shape[0]} → {new_width}x{new_height}")
                
                # JPEG 압축 품질을 60%로 설정하여 크기 대폭 감소
                encode_params = [cv2.IMWRITE_JPEG_QUALITY, 60]
                is_success, buffer = cv2.imencode('.jpg', overlay, encode_params)
                
                # 오버레이 이미지 메모리 해제 (인코딩 완료 후)
                del overlay
                
                if not is_success:
                    raise Exception("이미지 인코딩 실패")
                
                print(f"이미지 인코딩 완료, 버퍼 크기: {len(buffer)} bytes ({len(buffer)/1024/1024:.2f} MB)")
                
                # Base64 인코딩
                overlay_base64 = base64.b64encode(buffer).decode('utf-8')
                base64_size_mb = len(overlay_base64) / 1024 / 1024
                print(f"Base64 인코딩 완료, 길이: {len(overlay_base64)} chars ({base64_size_mb:.2f} MB)")
                
                # 버퍼 메모리 해제
                del buffer
                
                # 데이터 크기 확인 (Cloud Run 응답 크기 제한: 32MB)
                if base64_size_mb > 25:
                    print(f"⚠️ 경고: Base64 이미지가 너무 큼 ({base64_size_mb:.2f} MB). 추가 압축 시도...")
                    # 품질을 더 낮춰서 재시도 (오버레이를 다시 생성해야 하므로 이 경우는 스킵)
                    # 대신 에러 메시지 전송
                    raise Exception(f"이미지가 너무 큼 ({base64_size_mb:.2f} MB). 추가 압축이 필요합니다.")
                
                # 최종 결과 준비
                result_payload = {
                    'heatmap_image': f'data:image/jpeg;base64,{overlay_base64}',
                    'saliency_points': final_points,
                    'analysis': analysis_result,
                    'image_height': target_height,
                    'image_width': target_width
                }
                
                print(f"최종 결과 준비 완료: points={len(final_points)}, analysis keys={list(analysis_result.keys()) if analysis_result else 'None'}")
                
                # JSON 직렬화 전에 크기 확인
                result_json = json.dumps({
                    'step': '완료',
                    'progress': 100,
                    'result': result_payload
                })
                
                json_size_mb = len(result_json) / 1024 / 1024
                print(f"JSON 직렬화 완료, 길이: {len(result_json)} chars ({json_size_mb:.2f} MB)")
                
                # JSON이 너무 크면 에러 전송
                if json_size_mb > 30:
                    raise Exception(f"결과 데이터가 너무 큼 ({json_size_mb:.2f} MB). Cloud Run 응답 크기 제한 초과.")
                
                # 최종 결과 전송
                yield send_progress("결과 리포트 생성 중", 100)
                print("최종 결과 전송 시작...")
                
                result_message = f"data: {result_json}\n\n"
                yield result_message
                print("✅ 최종 결과 전송 완료")
                
            except Exception as e:
                print(f"결과 생성 중 오류 발생: {e}")
                traceback.print_exc()
                try:
                    error_msg = f"data: {json.dumps({'step': '오류', 'progress': 0, 'error': str(e)})}\n\n"
                    yield error_msg
                    print("에러 메시지 전송 완료")
                except Exception as e2:
                    print(f"에러 메시지 전송 실패: {e2}")
                    # 최소한의 에러 메시지라도 전송 시도
                    try:
                        yield f"data: {json.dumps({'step': '오류', 'progress': 0, 'error': '결과 생성 중 오류가 발생했습니다'})}\n\n"
                    except:
                        pass
                raise
            
        except Exception as e:
            print("Error occurred:")
            traceback.print_exc()
            try:
                error_msg = f"data: {json.dumps({'step': '오류', 'progress': 0, 'error': str(e)})}\n\n"
                yield error_msg
                print("에러 메시지 전송 완료")
            except Exception as e2:
                print(f"에러 메시지 전송 실패: {e2}")
                # 최소한의 에러 메시지라도 전송 시도
                try:
                    yield f"data: {json.dumps({'step': '오류', 'progress': 0, 'error': '알 수 없는 오류가 발생했습니다'})}\n\n"
                except:
                    pass
    
    return StreamingResponse(generate(), media_type="text/event-stream")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
