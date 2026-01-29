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
import gc
import sys
from typing import Tuple, List, Dict, Any

# psutil은 선택적 의존성 (메모리 모니터링용)
try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False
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

# Saliency processor는 선택적 의존성 (오류 시 graceful degradation)
try:
    from saliency_processor import create_saliency_overlay_image, create_saliency_map_from_gemini_points
    SALIENCY_AVAILABLE = True
except ImportError as e:
    safe_print(f"[Warning] Saliency processor를 로드할 수 없습니다: {str(e)}", flush=True)
    safe_print("[Warning] Saliency map 기능이 비활성화됩니다.", flush=True)
    SALIENCY_AVAILABLE = False
    def create_saliency_overlay_image(*args, **kwargs):
        return None, 0.0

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


def get_memory_usage_mb() -> float:
    """현재 프로세스의 메모리 사용량을 MB 단위로 반환"""
    if not PSUTIL_AVAILABLE:
        return 0.0
    try:
        process = psutil.Process(os.getpid())
        return process.memory_info().rss / 1024 / 1024
    except Exception:
        return 0.0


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

좌표 규칙 (매우 중요):
- box_2d=[ymin,xmin,ymax,xmax] 형식, 0-1000 정규화 좌표 사용
- 이미지 상단=0, 이미지 하단=1000 (y축)
- 이미지 왼쪽=0, 이미지 오른쪽=1000 (x축)
- 이미지 전체 영역을 사용하세요. 예: 이미지 중앙 요소는 y≈500, 이미지 하단 요소는 y≈800-1000
- 참고용 이미지 크기: {api_width}x{api_height}px

작업: 이미지 상단부터 하단까지 전체 스캔하여 보이는 모든 주요 디자인 요소(텍스트 블록, 제품 이미지, 배너, 아이콘, 인증 마크 등)를 빠짐없이 식별하고 이탈 위험도 분석

개수 규칙:
- 실제로 보이는 요소를 누락 없이 식별 (요소가 적으면 적게, 많으면 많이)
- 억지로 만들어내지 말 것: 여백이나 단순 배경은 요소로 취급하지 않음
- 상한선: 최대 25개 (넘으면 중요도 높은 것 우선)

규칙 (소비자 관점):
1. 기본 원칙: 당신은 이 상품 페이지를 처음 보는 소비자입니다. 기술적 분석이 아닌 소비자의 감정과 시각적 경험을 기준으로 판단하세요.

2. 정보 유형별 판단
    1) **필수 정보 (법적 고지, 인증 세부사항)**
    → 존재 여부만 확인, 이탈 위험 평가 제외
    → 단, 이 정보가 핵심 콘텐츠 영역을 과도하게 침범하면 "레이아웃 문제"로 별도 평가

    2) **핵심 정보 (제품 특징, 혜택)**
    → 이탈 위험 평가 대상

    3) **장식적 요소 (반복 이미지, 빈 공간, 배경으로 고려된 흐린 텍스트)**
    → 스크롤 효율성 관점에서 평가

3. 제품 이미지 특별 규칙:
   - 제품 이미지는 비주얼(디자인, 색상, 레이아웃, 시각적 매력)만 평가
   - 내부 텍스트 가독성은 평가하지 않음 ("이 제품이 갖고 싶은 비주얼인가?"만 판단)

4. 이탈 위험도(Bounce Risk) 판단 기준 (Strict Evaluation):
   *평가 시 주의: AI는 '관대한 평가자'가 아니라 '0.5초 만에 뒤로가기를 누르는 성격 급한 소비자'의 시각에서 냉정하게 판단할 것.*

   - **High (치명적 이탈 요인): "이걸 언제 다 읽어? / 무슨 말인지 모르겠어"**
     1) **인지 과부하:** 텍스트가 빽빽하게 뭉쳐있어(Wall of text) 읽기 싫어짐.
     2) **시각적 피로:** 제품의 주요 장점이나 소구 포인트가 분명함에도 가독성이 떨어짐.
     3) **맥락 단절:** 위 내용과 이어지지 않거나, 갑자기 쌩뚱맞은 이미지가 나와 흐름이 끊김.
     * "텍스트가 작다"의 판단 기준:
        - 해당 섹션에서 가장 중요한 메시지인데 눈에 안 들어옴 → 문제
        - 보조 정보인데 작음 → 문제 아님
        - 헤드라인으로서 충분한 시각적 존재감 있음 → 문제 아님
     * 이미지 내 텍스트 평가 예외:
        - 헤드라인/타이틀 역할의 텍스트가 이미지 영역의 주요 시각 요소로 기능하고 있다면, 단순히 "이미지 내 텍스트"라는 이유로 가독성 문제를 지적하지 말 것
        - 실제로 읽기 어려운 수준인지 상식적으로 판단

   - **Medium (잠재적 이탈 요인): "뭔가 매력적이지 않아 / 굳이 더 봐야 하나?"**
     1) **지루한 반복:** 의미 없는 이미지나 장식 요소가 반복되어 스크롤이 지루함.
     2) **정보 과잉:** 구매 결정에 불필요한 TMI(기술적 제원 등)가 상단에 배치됨.
     3) **약한 강조:** 중요한 혜택(할인, 성능)이 주변 요소에 묻혀 눈에 띄지 않음.
     4) **시선 분산:** 시선이 한 곳으로 모이지 않고 사방으로 흩어짐.

   - **Low (안전): "직관적이고 매력적임"**
     1) **즉각적 이해:** 0.5초 만에 핵심 메시지(혜택)가 뇌에 박힘.
     2) **명확한 위계:** 헤드라인 -> 이미지 -> 본문 순서로 시선이 자연스럽게 흐름.
     3) **강력한 후킹:** "더 읽어보고 싶다"는 호기심을 자극함.

5. 금지 사항:
   - 단순 기술적 분석 (핵심메시지가 아닌데 "텍스트가 작아서 모바일 가독성이 떨어진다")
   - 내용의 진위/신뢰성 판단 금지: "근거가 없다", "과장되었다", "신뢰하기 어렵다" 등 텍스트 내용의 사실 여부를 평가하지 말 것. 소비자는 카피의 진위를 검증하지 않고 시각적 매력에 반응함.
   - 텍스트 내용 기반 판단
   - **추측성 서술 금지**: "이미지가 잘려있다", "정보가 누락되었다", "확인하기 어렵다"와 같이 실제로 보이지 않는 내용을 추측하여 서술하지 말 것
   - **없는 문제 만들지 말 것**: 이미지에 명확히 보이는 시각적 문제만 지적. 보이지 않는 부분이나 가려진 부분에 대해 문제가 있다고 가정하지 말 것

6. drop_off_reason 작성 원칙 (매우 중요):
   - **오직 이미지에서 실제로 볼 수 있는 것만 기술**할 것
   - 추측이나 가정 금지 (예: "~일 수 있다", "~로 보인다", "~가 없어서" 등 사용 금지)
   - 구체적이고 시각적으로 확인 가능한 문제만 언급 (예: "텍스트가 배경과 대비가 낮아 읽기 어려움", "요소가 빽빽하게 배치됨")
   - 이미지에 정보가 명확히 보인다면 "확인하기 어렵다"고 하지 말 것

7. 평가 원칙 (Scoring Guidelines):
   - **기본값은 Medium이다:** 완벽하게 매력적이지 않다면 Low를 주지 마라.
   - **소비자가 읽지 않는 정보는 High Risk다:** 읽지 않고 스크롤을 내리게 만드는 섹션은 고객의 집중력을 갉아먹는 '이탈 가속 구간'으로 간주한다. (단순히 "읽지 않음"이 아니라 "흐름 방해"로 평가)
   - **시인성(Visibility)과 매력도(Attractiveness)를 구분하라:** 글씨가 잘 보인다고 해서 이탈하지 않는 것은 아니다. 내용이 지루하면 이탈한다.
   - **90점 이상 금지:** 애플(Apple) 공식 홈페이지 수준의 완벽한 UX가 아니라면, 집중도 90% 이상은 논리적으로 불가능하다. 비판적으로 점수를 깎아라.

- drop_off_risk: High/Medium/Low (소비자 관점, 엄격한 기준)
- High/Medium만 drop_off_reason 작성: **이미지에서 실제로 보이는 문제만** 구체적으로 기술 (추측 금지). Low는 빈 문자열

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
    
    # 부동소수점으로 정밀하게 계산 후 정수 변환
    ymin_n = int(ymin * 1000.0 / height)
    xmin_n = int(xmin * 1000.0 / width)
    ymax_n = int(ymax * 1000.0 / height)
    xmax_n = int(xmax * 1000.0 / width)
    
    ymin_n = _clamp_int(ymin_n, 0, 1000)
    xmin_n = _clamp_int(xmin_n, 0, 1000)
    ymax_n = _clamp_int(ymax_n, 0, 1000)
    xmax_n = _clamp_int(xmax_n, 0, 1000)
    
    # 최소 크기 보장: 0이 되는 것만 방지 (좌표를 변경하지 않음)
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
        if all(isinstance(v, (int, float)) for v in box):
            box_values = [int(v) for v in box]
            
            # convert_tile_coordinates_to_original에서 반환된 좌표는 항상 픽셀 좌표
            # 따라서 항상 정규화 필요
            # box_2d_px가 이미 있으면 픽셀 좌표로 확실히 판단
            # box_2d_px가 없어도 convert_tile_coordinates_to_original에서 반환된 좌표는
            # 항상 픽셀 좌표이므로, 항상 정규화 필요
            
            if "box_2d_px" not in out:
                out["box_2d_px"] = box_values
            out["box_2d"] = _normalize_box_2d_pixel_to_1000(box_values, width, height)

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

        # result_data가 리스트인 경우 처리 (배열 형식 응답)
        if isinstance(result_data, list):
            if result_data and isinstance(result_data[0], dict):
                result_data = result_data[0]
            else:
                result_data = {"points": result_data}
        
        # y좌표 범위 검증 및 스케일 보정
        if result_data and "points" in result_data:
            points = result_data.get("points", [])
            if points:
                y_values = []
                for p in points:
                    if "box_2d" in p and len(p["box_2d"]) >= 3:
                        y_values.append(p["box_2d"][0])  # ymin
                        y_values.append(p["box_2d"][2])  # ymax
                
                if y_values:
                    max_y = max(y_values)
                    
                    # 스케일 보정: max_y가 600 미만이면 비정상적으로 축소된 좌표로 판단
                    if max_y < 600 and max_y > 0:
                        scale_factor = 1000.0 / max_y
                        safe_print(f"[보정] 타일 {tile_index + 1} y좌표 스케일 보정 적용 (max={max_y}, x{scale_factor:.2f})", flush=True)
                        
                        for p in points:
                            if "box_2d" in p and len(p["box_2d"]) >= 4:
                                box = p["box_2d"]
                                box[0] = min(1000, int(box[0] * scale_factor))  # ymin
                                box[2] = min(1000, int(box[2] * scale_factor))  # ymax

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
        original_size_mb = len(contents) / 1024 / 1024
        safe_print(f"업로드된 파일 크기: {original_size_mb:.2f}MB, 파일명: {file.filename}", flush=True)
        
        pil_image = Image.open(io.BytesIO(contents))
        image_format = pil_image.format
        file_extension = file.filename.lower().split('.')[-1] if file.filename else ""
        
        safe_print(f"이미지 포맷 감지: PIL format={image_format}, 파일 확장자={file_extension}", flush=True)
        
        # PNG 파일인 경우 JPG로 변환하여 메모리 사용량 감소
        # 파일 확장자 또는 PIL format으로 PNG 확인
        is_png = (image_format == "PNG" or file_extension == "png")
        
        if is_png:
            safe_print("PNG 파일 감지, JPG로 변환 중...", flush=True)
            # 메모리 내에서 JPG로 변환 (품질 85%)
            jpg_buffer = io.BytesIO()
            pil_image.convert("RGB").save(jpg_buffer, format="JPEG", quality=85, optimize=True)
            jpg_size = jpg_buffer.tell()
            jpg_buffer.seek(0)
            pil_image = Image.open(jpg_buffer)
            safe_print(f"JPG 변환 완료 (원본: {original_size_mb:.2f}MB, 변환 후: {jpg_size / 1024 / 1024:.2f}MB, 압축률: {(1 - jpg_size/len(contents))*100:.1f}%)", flush=True)
        else:
            safe_print(f"PNG가 아니므로 변환하지 않음 (포맷: {image_format or file_extension})", flush=True)
        
        pil_image = pil_image.convert("RGB")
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

        # 2.5. Saliency map 생성 준비 (리사이즈된 전체 이미지 재구성)
        # 리사이즈된 전체 이미지 재구성
        safe_print("리사이즈된 전체 이미지 재구성 중...", flush=True)
        resized_full_image = np.zeros((total_image_height, total_image_width, 3), dtype=np.uint8)
        for tile in tiles:
            tile_h = tile.image.shape[0]
            resized_full_image[tile.y_offset:tile.y_offset + tile_h, :] = tile.image
        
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

        # 4.5. Gemini 분석 결과를 기반으로 Saliency map 생성
        # 요소 좌표를 정규화된 좌표(0-1000)로 변환 (saliency map 생성용)
        points_for_saliency = []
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
            points_for_saliency.append(pt_copy)
        
        # Saliency map 생성 (Gemini 기반)
        if SALIENCY_AVAILABLE and points_for_saliency:
            try:
                safe_print(f"Gemini 기반 Saliency map 생성 시작 ({len(points_for_saliency)}개 요소)...", flush=True)
                saliency_start = time.time()
                
                def generate_saliency():
                    """별도 스레드에서 saliency map 생성 (Gemini 점수 기반)"""
                    try:
                        overlay, proc_time = create_saliency_overlay_image(
                            resized_full_image,
                            gemini_points=points_for_saliency,  # Gemini 분석 결과 사용
                            alpha=0.9,  # 비집중 영역을 더 확실히 어둡게
                            gaussian_sigma=30.0,  # 커널 상한/약블러 기준
                            min_focus_diameter_px=300,  # 투명(집중) 최소 지름
                            max_focus_diameter_px=600,  # 투명(집중) 최대 지름
                            focus_threshold=0.65,  # 이 이상이면 '완전 투명'으로 취급
                            focus_softness=0.12,   # 경계 부드러움(작을수록 대비 강함)
                            gamma=1.8,             # 대비 곡선(클수록 오버레이 vs 투명 대비 강함)
                        )
                        return overlay, proc_time
                    except Exception as e:
                        safe_print(f"[Saliency] 오류: {str(e)}", flush=True)
                        import traceback
                        traceback.print_exc()
                        return None, 0.0
                
                # ThreadPoolExecutor로 별도 스레드에서 실행
                loop = asyncio.get_event_loop()
                executor = ThreadPoolExecutor(max_workers=1)
                saliency_future = loop.run_in_executor(executor, generate_saliency)
                saliency_overlay_image, saliency_time = await saliency_future
                executor.shutdown(wait=False)
                
                if saliency_overlay_image is not None:
                    safe_print(f"Gemini 기반 Saliency map 생성 완료: {saliency_time:.2f}초", flush=True)
                else:
                    safe_print("Saliency map 생성 실패 (기존 분석 결과는 정상 반환)", flush=True)
            except Exception as e:
                safe_print(f"Saliency map 생성 중 오류: {str(e)}", flush=True)
                import traceback
                traceback.print_exc()

        # 5. 최종 결과 준비 (히트맵 제거됨)
        # 요소 좌표를 정규화된 좌표(0-1000)로 변환
        final_points_normalized = []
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
            
            final_points_normalized.append(
                _ensure_point_schema_normalized_1000(
                    pt_copy, total_image_width, total_image_height
                )
            )

        # 5.5. Saliency map 오버레이 이미지를 base64로 인코딩
        heatmap_image_base64 = ""
        if saliency_overlay_image is not None:
            try:
                # RGB -> BGR 변환 (OpenCV는 BGR 사용)
                overlay_bgr = cv2.cvtColor(saliency_overlay_image, cv2.COLOR_RGB2BGR)
                # PNG로 인코딩
                ok, buf = cv2.imencode(".png", overlay_bgr, [cv2.IMWRITE_PNG_COMPRESSION, 6])
                if ok:
                    b64 = base64.b64encode(buf).decode("utf-8")
                    heatmap_image_base64 = f"data:image/png;base64,{b64}"
                    safe_print("Saliency 오버레이 이미지 인코딩 완료", flush=True)
                else:
                    safe_print("Saliency 오버레이 이미지 인코딩 실패", flush=True)
            except Exception as e:
                safe_print(f"Saliency 오버레이 이미지 인코딩 중 오류: {str(e)}", flush=True)

        # 디버그 오버레이 옵션 (히트맵과 무관한 별도 기능)
        debug_overlay_enabled = request.query_params.get("debug_overlay", "0") in (
            "1",
            "true",
            "True",
            "yes",
            "y",
        )
        debug_overlay_image = ""
        if debug_overlay_enabled:
            # 디버그 오버레이용 이미지 준비
            image_bgr = cv2.cvtColor(image_np, cv2.COLOR_RGB2BGR)
            resized_image_bgr = cv2.resize(
                image_bgr, (total_image_width, total_image_height)
            )
            debug_overlay_image = _render_debug_overlay_png_base64(
                resized_image_bgr=resized_image_bgr,
                points_normalized=final_points_normalized,
                width=total_image_width,
                height=total_image_height,
            )

        result_payload = {
            "heatmap_image": heatmap_image_base64,  # Saliency map 오버레이 이미지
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
