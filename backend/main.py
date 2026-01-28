"""
타일링 기반 이미지 분석 메인 엔드포인트
기존 복잡한 좌표 변환 로직을 제거하고 타일링 기반 단순 구조로 재작성
"""

import os
import io
import json
import cv2
import numpy as np
import base64
import traceback
import asyncio
import time
from typing import Tuple, List, Dict, Any
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi import Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from PIL import Image
from google import genai
from google.genai import types
from dotenv import load_dotenv

# 새로운 모듈 import
from image_processor import (
    split_image_into_tiles,
    prepare_tile_for_api,
    convert_tile_coordinates_to_original,
    merge_tile_results,
    validate_coordinates,
)
from coordinate_transformer import get_center_from_box_2d

# 환경 변수 로드
load_dotenv()


# Safe print function to handle encoding errors on Windows
def safe_print(message, flush=False):
    """Print with encoding error handling for Windows console"""
    try:
        print(message, flush=flush)
    except UnicodeEncodeError:
        # If encoding fails, try to encode with errors='ignore'
        try:
            print(message.encode("utf-8", errors="ignore").decode("utf-8"), flush=flush)
        except:
            # Last resort: print without special characters
            print(str(message)[:100], flush=flush)


app = FastAPI()

# CORS 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Gemini 클라이언트 (타임아웃 없음 - 기본값 사용)
def get_gemini_client():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        safe_print("Warning: GEMINI_API_KEY not found in env.")

    return genai.Client(api_key=api_key)


# 요청 간 최소 간격 관리 (Lock으로 동기화)
_last_gemini_request_time = 0
_gemini_lock = None  # 런타임에 초기화
MIN_REQUEST_INTERVAL = 1.0  # 최소 1초 간격


def _get_gemini_lock():
    global _gemini_lock
    if _gemini_lock is None:
        _gemini_lock = asyncio.Lock()
    return _gemini_lock


# Gemini API 재시도 로직 (Lock으로 race condition 방지)
async def call_gemini_with_retry(
    client, model, contents, config, max_retries=3, initial_delay=2
):
    """Gemini API 호출을 재시도 로직과 함께 실행"""
    global _last_gemini_request_time
    delay = initial_delay

    for attempt in range(max_retries):
        try:
            # Lock으로 요청 간격 보장 (race condition 방지)
            async with _get_gemini_lock():
                current_time = time.time()
                elapsed = current_time - _last_gemini_request_time
                if elapsed < MIN_REQUEST_INTERVAL:
                    wait_before_request = MIN_REQUEST_INTERVAL - elapsed
                    await asyncio.sleep(wait_before_request)
                _last_gemini_request_time = time.time()

            loop = asyncio.get_event_loop()
            executor = ThreadPoolExecutor(max_workers=1)

            def _call():
                return client.models.generate_content(
                    model=model, contents=contents, config=config
                )

            response = await loop.run_in_executor(executor, _call)
            return response

        except Exception as e:
            error_message = str(e)
            error_type = type(e).__name__

            status_code = None
            if hasattr(e, "status_code"):
                status_code = e.status_code
            elif hasattr(e, "code"):
                status_code = e.code

            if status_code is None:
                if "503" in error_message:
                    status_code = 503

            # 과부하/서버 오류만 재시도 (503 오류)
            is_overload_error = (
                status_code == 503
                or "503" in error_message
                or "overloaded" in error_message.lower()
                or "UNAVAILABLE" in error_message.upper()
                or "ServerError" in error_type
                or "503 UNAVAILABLE" in error_message
            )

            if is_overload_error:
                if attempt < max_retries - 1:
                    wait_time = delay * (2**attempt) * 2.5
                    safe_print(
                        f"서버 과부하 (503). {wait_time:.1f}초 후 재시도... (시도 {attempt + 1}/{max_retries})",
                        flush=True,
                    )
                    await asyncio.sleep(wait_time)
                    continue
                else:
                    raise Exception(
                        f"Gemini API 과부하. 잠시 후 다시 시도해주세요. (오류: {error_message})"
                    )
            else:
                raise

    raise Exception("Gemini API 호출 실패")


def extract_json_from_text(text):
    """텍스트에서 JSON 추출"""
    try:
        if "```json" in text:
            start = text.find("```json") + 7
            end = text.find("```", start)
            text = text[start:end].strip()
        elif "```" in text:
            start = text.find("```") + 3
            end = text.find("```", start)
            text = text[start:end].strip()

        return json.loads(text)
    except Exception:
        return {}


def create_analysis_prompt(
    api_width: int, api_height: int, is_last_tile: bool = False
) -> str:
    """타일 분석을 위한 짧은 프롬프트 생성"""

    analysis_part = ""
    if is_last_tile:
        analysis_part = ', "analysis": {"title": "상품명", "score": 85, "issues": ["문제1"], "suggestions": ["제안1"]}'
    else:
        analysis_part = ', "analysis": null'

    return f"""이커머스 상세페이지 이미지를 분석하세요.

좌표: box_2d=[ymin,xmin,ymax,xmax], 0-1000 정규화 좌표 사용
이미지 크기: {api_width}x{api_height}px

작업: 핵심 시각 요소 5-15개를 찾고 이탈 위험도 분석
- drop_off_risk: High/Medium/Low
- High/Medium만 drop_off_reason 작성, Low는 빈 문자열

JSON 형식으로 응답 (한글로 작성):
{{"points": [{{"type": "text", "label": "요소명", "score": 0.9, "box_2d": [50,100,120,900], "drop_off_risk": "Low", "drop_off_reason": ""}}]{analysis_part}}}"""


def _clamp_int(v: int, lo: int, hi: int) -> int:
    return max(lo, min(int(v), hi))


def _normalize_box_2d_pixel_to_1000(
    box_px: List[int], width: int, height: int
) -> List[int]:
    """픽셀 box_2d([ymin,xmin,ymax,xmax])를 0~1000 정규화 box_2d로 변환."""
    if not box_px or len(box_px) != 4 or width <= 0 or height <= 0:
        return [0, 0, 0, 0]
    ymin, xmin, ymax, xmax = box_px
    ymin_n = int(ymin * 1000 / height)
    xmin_n = int(xmin * 1000 / width)
    ymax_n = int(ymax * 1000 / height)
    xmax_n = int(xmax * 1000 / width)
    ymin_n = _clamp_int(ymin_n, 0, 1000)
    xmin_n = _clamp_int(xmin_n, 0, 1000)
    ymax_n = _clamp_int(ymax_n, 0, 1000)
    xmax_n = _clamp_int(xmax_n, 0, 1000)
    # 최소 크기 보장(정규화 공간)
    if ymax_n <= ymin_n:
        ymax_n = min(1000, ymin_n + 1)
    if xmax_n <= xmin_n:
        xmax_n = min(1000, xmin_n + 1)
    return [ymin_n, xmin_n, ymax_n, xmax_n]


def _ensure_point_schema_normalized_1000(
    pt: Dict[str, Any], width: int, height: int
) -> Dict[str, Any]:
    """
    최종 프론트 전달용 포인트 스키마를 정규화(0~1000)로 통일.
    - x/y: 0~1000
    - box_2d: 0~1000
    - box_2d_px: (선택) 디버깅용 원본 픽셀 박스
    """
    out = pt.copy()

    # x/y 정규화 보정
    if "x" in out and "y" in out:
        out["x"] = _clamp_int(out.get("x", 0), 0, 1000)
        out["y"] = _clamp_int(out.get("y", 0), 0, 1000)

    # box_2d 정규화 통일
    if "box_2d" in out and isinstance(out["box_2d"], list) and len(out["box_2d"]) == 4:
        box = out["box_2d"]
        # 기존 파이프라인에서는 box_2d가 픽셀일 수 있어 디버그로 보존하고 정규화로 변환
        if all(isinstance(v, (int, float)) for v in box):
            # 픽셀일 가능성이 높으므로 box_2d_px로 보관 후 정규화
            box_px = [int(v) for v in box]
            out["box_2d_px"] = box_px
            out["box_2d"] = _normalize_box_2d_pixel_to_1000(box_px, width, height)

    return out


def _box_iou_px(a: List[int], b: List[int]) -> float:
    """픽셀 box_2d([ymin,xmin,ymax,xmax]) IoU."""
    if not a or not b or len(a) != 4 or len(b) != 4:
        return 0.0
    ay1, ax1, ay2, ax2 = a
    by1, bx1, by2, bx2 = b
    inter_x1 = max(ax1, bx1)
    inter_y1 = max(ay1, by1)
    inter_x2 = min(ax2, bx2)
    inter_y2 = min(ay2, by2)
    iw = max(0, inter_x2 - inter_x1)
    ih = max(0, inter_y2 - inter_y1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0, ax2 - ax1) * max(0, ay2 - ay1)
    area_b = max(0, bx2 - bx1) * max(0, by2 - by1)
    denom = area_a + area_b - inter
    return float(inter / denom) if denom > 0 else 0.0


def _dedupe_elements_iou(
    elements: List[Dict[str, Any]],
    iou_threshold: float = 0.55,
    center_dist_px: int = 50,
) -> List[Dict[str, Any]]:
    """
    오버랩 구간 중복을 IoU 기반으로 제거.
    - box_2d가 있는 요소는 IoU로 병합
    - box_2d가 없으면 기존 거리 기준을 사용
    """
    if not elements:
        return []

    kept: List[Dict[str, Any]] = []
    total = len(elements)

    # 요소가 많으면 진행 상황 표시
    log_interval = max(1, total // 10) if total > 50 else total + 1

    for idx, elem in enumerate(elements):
        is_dup = False
        elem_box = elem.get("box_2d") if isinstance(elem.get("box_2d"), list) else None

        for k in kept:
            k_box = k.get("box_2d") if isinstance(k.get("box_2d"), list) else None

            # 1) 박스가 둘 다 있으면 IoU 기준
            if elem_box and k_box and len(elem_box) == 4 and len(k_box) == 4:
                iou = _box_iou_px([int(v) for v in elem_box], [int(v) for v in k_box])
                if iou >= iou_threshold:
                    # score가 더 높은 쪽을 남김(없으면 기존 유지)
                    elem_score = float(elem.get("score", 0) or 0)
                    k_score = float(k.get("score", 0) or 0)
                    if elem_score > k_score:
                        k.update(elem)
                    is_dup = True
                    break

            # 2) 박스가 없으면 중심 거리 기준(기존과 동일)
            if "x" in elem and "y" in elem and "x" in k and "y" in k:
                try:
                    dist = (
                        (elem["x"] - k["x"]) ** 2 + (elem["y"] - k["y"]) ** 2
                    ) ** 0.5
                    if dist < center_dist_px:
                        elem_score = float(elem.get("score", 0) or 0)
                        k_score = float(k.get("score", 0) or 0)
                        if elem_score > k_score:
                            k.update(elem)
                        is_dup = True
                        break
                except Exception:
                    pass

        if not is_dup:
            kept.append(elem)

        # 진행 상황 로깅
        if (idx + 1) % log_interval == 0 or idx == total - 1:
            safe_print(
                f"  중복 제거 진행: {idx + 1}/{total} ({len(kept)}개 유지)", flush=True
            )

    return kept


def _render_debug_overlay_png_base64(
    resized_image_bgr: np.ndarray,
    points_normalized: List[Dict[str, Any]],
    width: int,
    height: int,
    max_points: int = 80,
) -> str:
    """
    디버그용 오버레이 이미지 생성:
    - 기준 캔버스(폭 750 리사이즈 이미지) 위에 박스/번호/라벨을 직접 그린 PNG를 data URL로 반환
    - 좌표는 반드시 정규화(0~1000) 기준(points_normalized)을 사용
    """
    try:
        canvas = resized_image_bgr.copy()
    except Exception:
        return ""

    def norm_to_px(nx: int, ny: int) -> Tuple[int, int]:
        px = int((nx / 1000.0) * width)
        py = int((ny / 1000.0) * height)
        return px, py

    pts = points_normalized or []
    # 너무 많으면 상위 score 순으로 제한 (디버그 가시성/용량)
    pts_sorted = sorted(pts, key=lambda p: float(p.get("score", 0) or 0), reverse=True)[
        :max_points
    ]

    for i, pt in enumerate(pts_sorted):
        label = str(pt.get("label", "") or "")[:22]
        risk = pt.get("drop_off_risk", "")

        # 색상 (BGR)
        if risk == "High":
            color = (40, 40, 240)
        elif risk == "Medium":
            color = (0, 170, 255)
        else:
            color = (60, 200, 60)

        # 박스 그리기 (정규화 box_2d)
        box = pt.get("box_2d")
        if isinstance(box, list) and len(box) == 4:
            try:
                y1n, x1n, y2n, x2n = [int(v) for v in box]
                x1, y1 = norm_to_px(x1n, y1n)
                x2, y2 = norm_to_px(x2n, y2n)
                cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
            except Exception:
                pass

        # 중심점 + 번호
        try:
            nx = int(pt.get("x", 0) or 0)
            ny = int(pt.get("y", 0) or 0)
            cx, cy = norm_to_px(nx, ny)
            cv2.circle(canvas, (cx, cy), 10, color, -1)
            cv2.putText(
                canvas,
                str(i + 1),
                (cx - 7, cy + 5),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (255, 255, 255),
                2,
            )
            if label:
                cv2.putText(
                    canvas,
                    label,
                    (cx + 14, cy),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.45,
                    (0, 0, 0),
                    3,
                )
                cv2.putText(
                    canvas,
                    label,
                    (cx + 14, cy),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.45,
                    (255, 255, 255),
                    1,
                )
        except Exception:
            pass

    ok, buf = cv2.imencode(".png", canvas, [cv2.IMWRITE_PNG_COMPRESSION, 6])
    if not ok:
        return ""
    b64 = base64.b64encode(buf).decode("utf-8")
    return f"data:image/png;base64,{b64}"


async def analyze_tile(
    client,
    tile,
    tile_index: int,
    total_tiles: int,
    total_image_width: int,
    total_image_height: int,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """단일 타일을 분석합니다.

    좌표 변환 흐름:
    1. Gemini는 API에 전송된 이미지 기준 정규화 좌표(0-1000) 반환
    2. 정규화 좌표 → 타일 픽셀 좌표로 변환
    3. 타일 픽셀 좌표 + Y 오프셋 → 전체 이미지 좌표로 변환

    Args:
        client: Gemini 클라이언트
        tile: ImageTile 객체
        tile_index: 현재 타일 인덱스
        total_tiles: 전체 타일 수
        total_image_width: 전체 이미지 너비 (리사이즈된 이미지 기준)
        total_image_height: 전체 이미지 높이 (리사이즈된 이미지 기준)
    """
    tile_start_time = time.time()
    try:
        safe_print(f"타일 {tile_index + 1}/{total_tiles} 분석 시작...", flush=True)

        # 타일을 API 전송 형식으로 준비
        img_bytes, mime_type, api_width, api_height = prepare_tile_for_api(tile)

        # 프롬프트 생성
        is_last_tile = tile_index == total_tiles - 1
        prompt = create_analysis_prompt(
            api_width=api_width, api_height=api_height, is_last_tile=is_last_tile
        )

        # Gemini API 호출
        api_start = time.time()
        response = await call_gemini_with_retry(
            client=client,
            model="gemini-3-flash-preview",
            contents=[
                types.Part.from_bytes(data=img_bytes, mime_type=mime_type),
                prompt,
            ],
            config=types.GenerateContentConfig(
                temperature=0.0, response_mime_type="application/json"
            ),
            max_retries=3,
            initial_delay=2,
        )
        api_time = time.time() - api_start

        # JSON 파싱
        result_data = extract_json_from_text(response.text)

        # result_data가 리스트인 경우 처리
        if isinstance(result_data, list):
            if result_data and isinstance(result_data[0], dict):
                result_data = result_data[0]
            else:
                result_data = {"points": result_data}

        if not isinstance(result_data, dict):
            result_data = {}

        elements = result_data.get("points", [])
        analysis = result_data.get("analysis") if is_last_tile else {}

        # 타일 좌표를 전체 이미지 좌표로 변환
        converted_elements = []
        for i, elem in enumerate(elements):
            try:
                converted = convert_tile_coordinates_to_original(
                    elem,
                    tile,
                    api_width,
                    api_height,
                    total_image_width,
                    total_image_height,
                )
                converted = validate_coordinates(
                    converted, total_image_width, total_image_height
                )
                converted_elements.append(converted)
            except Exception as e:
                continue

        total_time = time.time() - tile_start_time
        safe_print(
            f"[OK] 타일 {tile_index + 1}/{total_tiles} 완료: {len(converted_elements)}개 요소 발견 (총 {total_time:.2f}초, API: {api_time:.2f}초)",
            flush=True,
        )

        return converted_elements, analysis
    except Exception as e:
        safe_print(f"타일 {tile_index + 1}/{total_tiles} 분석 중 오류: {e}", flush=True)
        traceback.print_exc()
        # 오류가 발생해도 빈 결과를 반환하여 다른 타일 처리는 계속 진행
        return [], {}


@app.post("/analyze")
async def analyze_image(request: Request, file: UploadFile = File(...)):
    """이미지 분석 엔드포인트 (타일링 기반, JSON 응답)"""
    try:
        client = get_gemini_client()

        # 1. 이미지 로드
        safe_print("이미지 로딩 중...", flush=True)
        contents = await file.read()
        pil_image = Image.open(io.BytesIO(contents)).convert("RGB")
        image_np = np.array(pil_image)

        original_height, original_width = image_np.shape[:2]
        safe_print(f"원본 이미지 크기: {original_width}x{original_height}", flush=True)

        # 2. 타일로 분할 (오버랩으로 경계 요소 인식 안정화)
        safe_print("이미지 타일 분할 중...", flush=True)
        target_width = 750
        max_tile_height = 2500
        overlap = 200
        tiles = split_image_into_tiles(
            image_np,
            max_tile_height=max_tile_height,
            target_width=target_width,
            overlap=overlap,
        )

        # 전체 이미지 크기 계산 (리사이즈된 이미지 기준)
        # tiles[0].original_height는 리사이즈된 전체 이미지의 높이입니다
        total_image_width = target_width
        total_image_height = tiles[0].original_height
        safe_print(
            f"이미지를 {len(tiles)}개 타일로 분할 (전체 크기: {total_image_width}x{total_image_height})",
            flush=True,
        )

        # 3. 타일 병렬 분석
        safe_print("AI 분석 중...", flush=True)
        all_tile_results = []
        analysis_result = {}

        # 타일을 병렬로 분석 (실제 병렬 실행)
        safe_print(f"타일 병렬 분석 시작: {len(tiles)}개 타일", flush=True)
        start_time = time.time()

        tasks = []
        for i, tile in enumerate(tiles):
            task = analyze_tile(
                client, tile, i, len(tiles), total_image_width, total_image_height
            )
            tasks.append(task)

        # asyncio.gather로 실제 병렬 실행 (순서 보장)
        # return_exceptions=True: 하나의 타일이 실패해도 나머지는 계속 진행
        safe_print("모든 타일 분석 시작 (병렬)...", flush=True)
        results = await asyncio.gather(*tasks, return_exceptions=True)
        elapsed_time = time.time() - start_time
        safe_print(f"전체 타일 분석 완료: {elapsed_time:.2f}초", flush=True)

        # 결과 처리
        for i, result in enumerate(results):
            try:
                if isinstance(result, Exception):
                    safe_print(
                        f"[FAIL] 타일 {i + 1} 오류: {str(result)[:100]}", flush=True
                    )
                elif isinstance(result, tuple) and len(result) == 2:
                    elements, analysis = result
                    all_tile_results.append(elements)
                    if analysis:
                        analysis_result = analysis
            except Exception as e:
                safe_print(f"타일 {i + 1} 결과 처리 중 오류: {e}", flush=True)

        # 4. 타일 결과 통합
        safe_print("타일 결과 통합 중...", flush=True)
        merged_elements = merge_tile_results(
            all_tile_results, total_image_width, total_image_height
        )
        safe_print(f"타일 결과 통합 완료: {len(merged_elements)}개 요소", flush=True)

        # 중복 제거 (IoU 기반)
        safe_print(f"중복 제거 시작: {len(merged_elements)}개 요소...", flush=True)
        filtered_elements = _dedupe_elements_iou(
            merged_elements, iou_threshold=0.55, center_dist_px=50
        )
        safe_print(f"중복 제거 완료: {len(filtered_elements)}개 요소", flush=True)

        # 5. 히트맵 생성
        safe_print(
            f"히트맵 생성 시작 (이미지 크기: {total_image_width}x{total_image_height})...",
            flush=True,
        )
        image_bgr = cv2.cvtColor(image_np, cv2.COLOR_RGB2BGR)
        resized_image_bgr = cv2.resize(
            image_bgr, (total_image_width, total_image_height)
        )

        # 요소 좌표를 정규화된 좌표(0-1000)로 변환 (히트맵 생성 함수 입력용)
        heatmap_points = []
        for elem in filtered_elements:
            pt_copy = elem.copy()
            if "x" in elem and "y" in elem:
                pt_copy["x"] = int(elem["x"] * 1000 / total_image_width)
                pt_copy["y"] = int(elem["y"] * 1000 / total_image_height)
            elif "box_2d" in elem:
                box = elem["box_2d"]
                center_x, center_y = get_center_from_box_2d(box)
                pt_copy["x"] = int(center_x * 1000 / total_image_width)
                pt_copy["y"] = int(center_y * 1000 / total_image_height)
            heatmap_points.append(pt_copy)

        # 6. 히트맵 직접 생성 (Gaussian 블러 기반)
        height, width = resized_image_bgr.shape[:2]
        heatmap = np.zeros((height, width), dtype=np.float32)

        # 포인트 크기에 따른 Sigma 계산 (너비 기준 + 상한선)
        # 긴 이미지(750x20000 등)에서 높이 기준 계산 시 ROI가 비정상적으로 커지는 문제 방지
        sigma = min(width * 0.03, 50)  # 최대 50px로 제한

        # 각 포인트에 Gaussian blob 추가
        total_points = len(heatmap_points)
        safe_print(
            f"  Gaussian blob 계산 중: {total_points}개 포인트 (sigma={sigma:.1f}, roi_size={int(sigma * 4)}px)...",
            flush=True,
        )
        for idx, pt in enumerate(heatmap_points):
            px = int((pt.get("x", 0) / 1000.0) * width)
            py = int((pt.get("y", 0) / 1000.0) * height)

            if 0 <= px < width and 0 <= py < height:
                score = pt.get("score", 1.0)

                # 효율적인 Gaussian blob 생성 (전체 이미지 대신 ROI만)
                roi_size = int(sigma * 4)
                x1 = max(0, px - roi_size)
                x2 = min(width, px + roi_size)
                y1 = max(0, py - roi_size)
                y2 = min(height, py + roi_size)

                # ROI 내에서 Gaussian 계산
                yy, xx = np.mgrid[y1:y2, x1:x2]
                gaussian = np.exp(-((xx - px) ** 2 + (yy - py) ** 2) / (2 * sigma**2))
                heatmap[y1:y2, x1:x2] += gaussian * score

            # 진행 로그 (20개마다 또는 마지막)
            if (idx + 1) % 20 == 0 or idx == total_points - 1:
                safe_print(
                    f"  히트맵 포인트 처리: {idx + 1}/{total_points}", flush=True
                )

        # 정규화
        if np.max(heatmap) > 0:
            heatmap = heatmap / np.max(heatmap)

        # 대비 강화 (더 강한 감마 보정으로 집중 영역과 비집중 영역 대비 확대)
        heatmap = np.power(heatmap, 0.4)  # 0.7 → 0.4로 변경하여 대비 강화

        # uint8로 변환
        heatmap_uint8 = (heatmap * 255).astype(np.uint8)
        safe_print("히트맵 생성 완료, 인코딩 중...", flush=True)

        # 7. 히트맵을 PNG로 인코딩 (스포트라이트 스타일)

        # 파란색 RGBA 이미지 생성
        heatmap_rgba = np.zeros((height, width, 4), dtype=np.uint8)
        heatmap_rgba[:, :, 0] = 0  # R = 0
        heatmap_rgba[:, :, 1] = 50  # G = 50 (약간의 녹색으로 시안 느낌)
        heatmap_rgba[:, :, 2] = 170  # B = 170 (진한 파란색)

        # 알파 채널: 집중도 높은 곳 = 완전 투명(0), 낮은 곳 = 반투명 검정(높은 값)
        # heatmap_uint8: 0(집중 안됨) ~ 255(집중됨)
        # 역전하여 알파 계산: 집중도 높으면 알파 낮음(투명), 낮으면 알파 높음(어둡게)
        inverted = 255 - heatmap_uint8

        # 알파 값 조정: 강한 대비 그라데이션
        # 집중도 0% → 알파 220 (매우 어둡게), 집중도 100% → 알파 0 (완전 투명)
        # 감마 보정을 더 강하게 하여 비집중 영역을 더 어둡게
        alpha_normalized = inverted.astype(np.float32) / 255.0
        alpha_normalized = np.power(
            alpha_normalized, 0.4
        )  # 0.5 → 0.4로 변경하여 더 강한 대비
        alpha = (alpha_normalized * 220).astype(
            np.uint8
        )  # 최대 알파 240 → 220으로 조정
        heatmap_rgba[:, :, 3] = alpha

        final_points = heatmap_points

        # 이미지가 너무 크면 추가 리사이징
        MAX_HEIGHT = 6000
        if heatmap_rgba.shape[0] > MAX_HEIGHT:
            scale = MAX_HEIGHT / heatmap_rgba.shape[0]
            new_width = int(heatmap_rgba.shape[1] * scale)
            heatmap_rgba = cv2.resize(heatmap_rgba, (new_width, MAX_HEIGHT))

        # PNG 인코딩
        encode_params = [cv2.IMWRITE_PNG_COMPRESSION, 6]
        is_success, buffer = cv2.imencode(".png", heatmap_rgba, encode_params)

        if not is_success:
            raise HTTPException(status_code=500, detail="히트맵 이미지 인코딩 실패")

        heatmap_base64 = base64.b64encode(buffer).decode("utf-8")
        base64_size_mb = len(heatmap_base64) / 1024 / 1024

        if base64_size_mb > 25:
            raise HTTPException(
                status_code=500,
                detail=f"히트맵 이미지가 너무 큼 ({base64_size_mb:.2f} MB)",
            )

        # 최종 결과 준비
        final_points_normalized = [
            _ensure_point_schema_normalized_1000(
                pt, total_image_width, total_image_height
            )
            for pt in (final_points or [])
        ]

        # 디버그 오버레이 옵션
        debug_overlay_enabled = request.query_params.get("debug_overlay", "0") in (
            "1",
            "true",
            "True",
            "yes",
            "y",
        )
        debug_overlay_image = ""
        if debug_overlay_enabled:
            debug_overlay_image = _render_debug_overlay_png_base64(
                resized_image_bgr=resized_image_bgr,
                points_normalized=final_points_normalized,
                width=total_image_width,
                height=total_image_height,
            )

        result_payload = {
            "heatmap_image": f"data:image/png;base64,{heatmap_base64}",
            "saliency_points": final_points_normalized,
            "analysis": analysis_result,
            "image_height": total_image_height,
            "image_width": total_image_width,
        }

        if debug_overlay_image:
            result_payload["debug_overlay_image"] = debug_overlay_image

        safe_print("[OK] 분석 완료", flush=True)
        return JSONResponse(
            content=result_payload, media_type="application/json; charset=utf-8"
        )

    except HTTPException:
        raise
    except Exception as e:
        safe_print("Error occurred:", flush=True)
        traceback.print_exc()
        # Sanitize error message to avoid encoding issues on Windows
        error_msg = str(e)
        # Remove emojis and non-ASCII characters
        error_msg = error_msg.encode("ascii", errors="ignore").decode("ascii")
        if not error_msg:
            error_msg = "Unknown error occurred"
        raise HTTPException(status_code=500, detail=error_msg)


if __name__ == "__main__":
    import uvicorn

    # Windows에서 8080 포트 점유 충돌이 자주 발생하므로,
    # 환경변수 PORT로 실행 포트를 바꿀 수 있도록 지원합니다.
    # 예) PowerShell: $env:PORT=8081; python main.py
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port)
