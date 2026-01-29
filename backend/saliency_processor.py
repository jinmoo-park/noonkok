"""
Saliency map 생성 및 오버레이 처리 모듈
Gemini가 찾은 요소들의 점수를 기반으로 시선 집중도 맵을 생성하고 오버레이합니다.
FASA 없이 순수하게 Gemini 점수만 사용합니다.
"""

import numpy as np
import cv2
import time
from typing import Tuple, Optional, List, Dict, Any
from scipy import ndimage


# FASA 관련 함수 제거됨 - Gemini 점수만 사용

def overlay_saliency_on_image(
    original_image_rgb: np.ndarray,
    saliency_map: np.ndarray,
    alpha: float = 0.9,
    focus_threshold: float = 0.65,  # 미사용 (호환용)
    focus_softness: float = 0.12,   # 미사용 (호환용)
    gamma: float = 1.8,
    colormap: int = None  # 사용하지 않음
) -> np.ndarray:
    """
    Saliency map을 원본 이미지에 오버레이합니다.
    - 집중도(saliency)에 비례해 투명도 적용: 높을수록 투명, 낮을수록 보라색 오버레이
    - 72% / 80% / 88% 등 점수 차이가 시각적으로 구분되도록 비례 매핑 (threshold 미사용)
    
    Args:
        original_image_rgb: 원본 RGB 이미지
        saliency_map: 0-255 범위의 grayscale saliency map (높은 값 = 집중)
        alpha: 최대 오버레이 투명도 (0.0-1.0)
        gamma: 대비 강화용 감마 (기본 1.8)
    
    Returns:
        오버레이된 RGB 이미지
    """
    # 이미지 크기 확인 및 조정
    orig_h, orig_w = original_image_rgb.shape[:2]
    sal_h, sal_w = saliency_map.shape[:2]
    
    if orig_h != sal_h or orig_w != sal_w:
        saliency_map = cv2.resize(saliency_map, (orig_w, orig_h), interpolation=cv2.INTER_LINEAR)
    
    # Saliency map 정규화 (0-1 범위)
    saliency_normalized = saliency_map.astype(np.float32) / 255.0

    # 점수(집중도)에 비례해 오버레이 투명도 결정 — threshold로 자르지 않음
    # - saliency 높음(88%) → overlay_alpha 낮음 → 더 투명
    # - saliency 낮음(72%) → overlay_alpha 높음 → 더 어두움
    # - 최저/최대 대비는 gamma로 유지
    # base: 비집중도 = 1 - saliency (0이면 완전 투명, 1이면 최대 오버레이)
    x = 1.0 - saliency_normalized
    x = np.clip(x, 0.0, 1.0)
    # 감마로 대비 유지 (어두운 쪽은 더 진하게, 밝은 쪽은 더 밝게)
    x = np.power(x, float(gamma))
    overlay_alpha = x * float(alpha)
    
    # 비집중 영역 오버레이 색 (더 어두운 보라색, 대비 강화)
    # RGB(55, 0, 75) 정도로 어둡게
    purple_color = np.array([55, 0, 75], dtype=np.float32)  # RGB
    
    # 보라색 오버레이 이미지 생성
    overlay_color = np.zeros_like(original_image_rgb, dtype=np.float32)
    overlay_color[:, :] = purple_color
    
    # Alpha 마스크를 3채널로 확장
    overlay_alpha_3d = np.stack([overlay_alpha, overlay_alpha, overlay_alpha], axis=2)
    
    # 오버레이 적용: 원본 * (1 - alpha) + 보라색 * alpha
    # 집중되는 부분 (높은 saliency) = overlay_alpha가 낮음 = 원본이 많이 보임
    # 집중 안 되는 부분 (낮은 saliency) = overlay_alpha가 높음 = 보라색이 많이 보임
    # 오버레이 적용: 원본을 확실히 어둡게 + 보라색 살짝 입히기
    # (대비는 overlay_alpha가 책임지고, 색은 보조 역할)
    result = (
        original_image_rgb.astype(np.float32) * (1.0 - overlay_alpha_3d) +
        overlay_color * overlay_alpha_3d
    )
    
    return result.astype(np.uint8)


def create_saliency_map_from_gemini_points(
    image_width: int,
    image_height: int,
    points: List[Dict[str, Any]],
    gaussian_sigma: float = 30.0,
    min_focus_diameter_px: int = 300,
    max_focus_diameter_px: int = 600,
    size_to_radius_scale: float = 0.6,
) -> np.ndarray:
    """
    Gemini가 찾은 요소들의 위치와 점수를 기반으로 saliency map을 생성합니다.
    집중 영역은 원형(동그라미)으로 그립니다.
    
    Args:
        image_width: 이미지 너비
        image_height: 이미지 높이
        points: Gemini가 찾은 요소 리스트 (정규화 좌표 0-1000, score 포함)
        gaussian_sigma: 기본 블러/커널 상한용 파라미터 (기본값: 30.0)
        min_focus_diameter_px: 투명(집중) 영역 최소 지름 (기본값: 300px)
        max_focus_diameter_px: 투명(집중) 영역 최대 지름 (기본값: 600px)
        size_to_radius_scale: 요소 크기→반경 변환 스케일 (기본값: 0.6)
    
    Returns:
        0-255 범위의 grayscale saliency map
    """
    # 빈 saliency map 생성
    saliency_map = np.zeros((image_height, image_width), dtype=np.float32)
    
    if not points:
        # 요소가 없으면 전체를 낮은 saliency로 설정
        return np.zeros((image_height, image_width), dtype=np.uint8)
    
    # Score 범위 계산 (정규화 전)
    scores = []
    for point in points:
        score = float(point.get("score", 0.5) or 0.5)
        if score > 1.0:
            score = score / 100.0
        scores.append(max(0.0, min(1.0, score)))
    
    # Score 범위를 더 넓게 사용하기 위해 min-max scaling
    if scores:
        min_score = min(scores)
        max_score = max(scores)
        score_range = max_score - min_score if max_score > min_score else 1.0
    else:
        min_score = 0.0
        max_score = 1.0
        score_range = 1.0
    
    print(f"[Saliency] Score 범위: {min_score:.2f} - {max_score:.2f} (범위: {score_range:.2f})", flush=True)
    
    # 반경(지름 기준) 클램프 값 (px)
    min_radius = max(1.0, float(min_focus_diameter_px) / 2.0)
    max_radius = max(min_radius, float(max_focus_diameter_px) / 2.0)

    # 각 요소에 대해 Gaussian heatmap 생성
    for point in points:
        # 좌표 추출 (정규화 좌표 0-1000 또는 픽셀 좌표)
        x_px = None
        y_px = None
        box = None
        
        if "x" in point and "y" in point:
            # 정규화 좌표(0-1000)를 픽셀 좌표로 변환
            x_norm = float(point.get("x", 0))
            y_norm = float(point.get("y", 0))
            x_px = int((x_norm / 1000.0) * image_width)
            y_px = int((y_norm / 1000.0) * image_height)
        elif "box_2d" in point:
            box = point["box_2d"]
            # box_2d: [ymin, xmin, ymax, xmax] (정규화 좌표 0-1000 또는 픽셀 좌표)
            ymin, xmin, ymax, xmax = box
            # 정규화 좌표인지 확인 (1000 이하면 정규화 좌표)
            if xmax <= 1000 and ymax <= 1000:
                # 정규화 좌표를 픽셀 좌표로 변환
                x_px = int(((xmin + xmax) / 2.0 / 1000.0) * image_width)
                y_px = int(((ymin + ymax) / 2.0 / 1000.0) * image_height)
            else:
                # 픽셀 좌표
                x_px = int((xmin + xmax) / 2)
                y_px = int((ymin + ymax) / 2)
        else:
            continue
        
        # 좌표 범위 검증
        x_px = max(0, min(x_px, image_width - 1))
        y_px = max(0, min(y_px, image_height - 1))
        
        # Score 가져오기 (0-1 범위로 정규화, 없으면 0.5)
        raw_score = float(point.get("score", 0.5) or 0.5)
        if raw_score > 1.0:
            raw_score = raw_score / 100.0  # 0-100 범위를 0-1로 변환
        raw_score = max(0.0, min(1.0, raw_score))
        
        # Score를 더 넓은 범위로 확장 (min-max scaling)
        # 차이를 더 명확하게 만들기 위해
        if score_range > 0:
            normalized_score = (raw_score - min_score) / score_range
        else:
            normalized_score = raw_score
        
        # Score를 0.0-1.0 범위로 사용하여 차이를 최대한 명확하게
        # 최소값도 0으로 시작해서 차이가 더 명확하게 보이도록
        expanded_score = normalized_score  # 0.0-1.0 범위 (차이 최대화)
        
        # 요소 크기(박스) 기반으로 "투명 영역 반경"을 결정하되 300~600px(지름)으로 클램프
        element_size_px: float
        if box is not None:
            ymin, xmin, ymax, xmax = box
            if xmax <= 1000 and ymax <= 1000:
                # 정규화 좌표를 픽셀 크기로 변환
                box_width_px = float(xmax - xmin) / 1000.0 * float(image_width)
                box_height_px = float(ymax - ymin) / 1000.0 * float(image_height)
            else:
                box_width_px = float(xmax - xmin)
                box_height_px = float(ymax - ymin)
            element_size_px = max(box_width_px, box_height_px)
        else:
            # 박스가 없으면 기본 크기
            element_size_px = (min_radius + max_radius)

        desired_radius = element_size_px * float(size_to_radius_scale)
        desired_radius = max(min_radius, min(max_radius, desired_radius))

        # Gaussian sigma는 desired_radius 기준으로 설정 (radius 지점에서도 영향이 남도록)
        # sigma ≈ radius / 1.6  → d=radius에서 약 0.3 수준
        adaptive_sigma = max(8.0, desired_radius / 1.6)
        
        # 단일 점에 대한 Gaussian heatmap 생성
        # 작은 영역만 생성하여 성능 최적화
        # 커널 크기는 desired_radius(지름) 기반으로 강제 (최소/최대 지름 요구 반영)
        kernel_size = int(desired_radius * 2) + 1
        kernel_size = max(5, min(kernel_size, min(image_width, image_height) - 1))
        
        # Kernel이 홀수여야 함
        if kernel_size % 2 == 0:
            kernel_size += 1
        
        # 작은 heatmap 생성
        half_kernel = kernel_size // 2
        y_start = max(0, y_px - half_kernel)
        y_end = min(image_height, y_px + half_kernel + 1)
        x_start = max(0, x_px - half_kernel)
        x_end = min(image_width, x_px + half_kernel + 1)
        
        # 작은 영역에 대한 좌표
        local_y = y_px - y_start
        local_x = x_px - x_start
        local_height = y_end - y_start
        local_width = x_end - x_start
        
        # 원형(동그라미) Gaussian kernel 생성: 반경 밖은 0
        y_coords, x_coords = np.ogrid[0:local_height, 0:local_width]
        dist_sq = (x_coords - local_x) ** 2 + (y_coords - local_y) ** 2
        gaussian = np.exp(-dist_sq / (2 * adaptive_sigma ** 2))
        # 원형 마스크: desired_radius 안만 유지 (네모가 아닌 동그라미로 표시)
        circular_mask = (dist_sq <= desired_radius ** 2).astype(np.float32)
        gaussian = gaussian * circular_mask
        
        # Score를 곱하여 가중치 적용 (확장된 score 사용)
        weighted_gaussian = gaussian * expanded_score * 255.0
        
        # 전체 saliency map에 추가 (최대값 사용)
        saliency_map[y_start:y_end, x_start:x_end] = np.maximum(
            saliency_map[y_start:y_end, x_start:x_end],
            weighted_gaussian
        )
    
    # 전체 이미지에 약한 Gaussian blur 적용 (차이를 유지하면서 부드럽게)
    # blur를 줄여서 차이를 더 명확하게
    if saliency_map.max() > 0:
        # 약한 blur만 적용
        saliency_map = ndimage.gaussian_filter(saliency_map, sigma=8.0)
        
        # Score 차이를 유지하기 위해 정규화를 덜 함
        # 각 요소의 score 차이가 saliency map 값 차이로 명확히 보이도록
        min_val = saliency_map.min()
        max_val = saliency_map.max()
        if max_val > min_val:
            # 선형 스트레칭: min을 0으로, max를 255로
            # 하지만 score 차이를 유지하기 위해 전체 범위를 사용
            saliency_map = ((saliency_map - min_val) / (max_val - min_val) * 255.0).astype(np.uint8)
        else:
            saliency_map = saliency_map.astype(np.uint8)
    else:
        saliency_map = saliency_map.astype(np.uint8)
    
    print(f"[Saliency] Saliency map 범위: {saliency_map.min()} - {saliency_map.max()}", flush=True)
    print(f"[Saliency] Score 차이 반영 확인: {len(points)}개 요소 처리됨", flush=True)
    
    return saliency_map


def create_saliency_overlay_image(
    original_image_rgb: np.ndarray,
    gemini_points: List[Dict[str, Any]],
    alpha: float = 0.9,
    gaussian_sigma: float = 30.0,
    min_focus_diameter_px: int = 300,
    max_focus_diameter_px: int = 600,
    focus_threshold: float = 0.65,
    focus_softness: float = 0.12,
    gamma: float = 1.8,
) -> Tuple[Optional[np.ndarray], float]:
    """
    Gemini가 찾은 요소들의 점수를 기반으로 saliency map을 생성하고 오버레이합니다.
    집중 영역은 원형(300~600px 지름)으로 표시합니다.
    
    Args:
        original_image_rgb: 원본 RGB 이미지
        gemini_points: Gemini가 찾은 요소 리스트 (정규화 좌표 0-1000, score 포함)
        alpha: 오버레이 투명도 (기본값: 0.9)
        gaussian_sigma: 기본 블러/커널 상한용 파라미터 (기본값: 30.0)
        min_focus_diameter_px: 투명(집중) 영역 최소 지름 (기본값: 300px)
        max_focus_diameter_px: 투명(집중) 영역 최대 지름 (기본값: 600px)
    
    Returns:
        (overlay_image, total_time): 오버레이된 이미지와 총 처리 시간
    """
    try:
        height, width = original_image_rgb.shape[:2]
        
        # Gemini 기반 saliency map 생성
        print(f"[Saliency] Gemini 점수 기반 saliency map 생성 중... ({len(gemini_points)}개 요소)", flush=True)
        saliency_start = time.time()
        saliency_map = create_saliency_map_from_gemini_points(
            width,
            height,
            gemini_points,
            gaussian_sigma=gaussian_sigma,
            min_focus_diameter_px=min_focus_diameter_px,
            max_focus_diameter_px=max_focus_diameter_px,
        )
        saliency_time = time.time() - saliency_start
        print(f"[Saliency] Saliency map 생성 완료: {saliency_time:.2f}초", flush=True)
        
        # 오버레이 생성
        overlay_start = time.time()
        overlay_image = overlay_saliency_on_image(
            original_image_rgb,
            saliency_map,
            alpha=alpha,
            focus_threshold=focus_threshold,
            focus_softness=focus_softness,
            gamma=gamma,
        )
        overlay_time = time.time() - overlay_start
        
        total_time = saliency_time + overlay_time
        print(f"[Saliency] 오버레이 생성 완료: {overlay_time:.2f}초 (총 {total_time:.2f}초)", flush=True)
        
        return overlay_image, total_time
        
    except Exception as e:
        print(f"[Saliency] 오류 발생: {str(e)}", flush=True)
        import traceback
        traceback.print_exc()
        return None, 0.0
