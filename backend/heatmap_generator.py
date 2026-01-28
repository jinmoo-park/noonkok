"""
개선된 히트맵 생성 모듈
시각적 중요도 분석과 레이아웃 패턴을 고려한 히트맵을 생성합니다.
"""
import cv2
import numpy as np
from typing import List, Dict, Any, Tuple
from scipy import ndimage


def calculate_visual_saliency(image_bgr: np.ndarray) -> np.ndarray:
    """
    이미지의 시각적 중요도(Saliency) 맵을 계산합니다.
    색상 대비, 텍스처 등을 고려합니다.
    
    Args:
        image_bgr: BGR 형식의 이미지
    
    Returns:
        정규화된 중요도 맵 (0-1)
    """
    # 그레이스케일 변환
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    
    # 가우시안 블러로 노이즈 제거
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    
    # 라플라시안으로 엣지 강도 계산
    laplacian = cv2.Laplacian(blurred, cv2.CV_64F)
    edge_strength = np.abs(laplacian)
    
    # 색상 대비 계산 (각 채널의 표준편차)
    lab = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB)
    l_channel = lab[:, :, 0]
    a_channel = lab[:, :, 1]
    b_channel = lab[:, :, 2]
    
    # 로컬 대비 계산 (각 채널의 로컬 표준편차)
    l_std = ndimage.generic_filter(l_channel, np.std, size=5)
    a_std = ndimage.generic_filter(a_channel, np.std, size=5)
    b_std = ndimage.generic_filter(b_channel, np.std, size=5)
    
    # 종합 중요도 (엣지 강도 + 색상 대비)
    saliency = edge_strength + (l_std + a_std + b_std) / 3.0
    
    # 정규화
    if np.max(saliency) > 0:
        saliency = saliency / np.max(saliency)
    
    return saliency.astype(np.float32)


def calculate_text_density(image_bgr: np.ndarray) -> np.ndarray:
    """
    텍스트 밀도를 계산합니다.
    작은 영역에서 높은 엣지 밀도는 텍스트일 가능성이 높습니다.
    
    Args:
        image_bgr: BGR 형식의 이미지
    
    Returns:
        정규화된 텍스트 밀도 맵 (0-1)
    """
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    
    # 엣지 검출
    edges = cv2.Canny(gray, 50, 150)
    
    # 작은 윈도우로 엣지 밀도 계산
    kernel_size = 15
    kernel = np.ones((kernel_size, kernel_size), np.float32) / (kernel_size * kernel_size)
    density = cv2.filter2D(edges.astype(np.float32), -1, kernel)
    
    # 정규화
    if np.max(density) > 0:
        density = density / np.max(density)
    
    return density.astype(np.float32)


def calculate_layout_weight(y: int, image_height: int) -> float:
    """
    레이아웃 패턴을 고려한 위치 가중치를 계산합니다.
    F-패턴과 Z-패턴을 고려합니다.
    
    Args:
        y: Y 좌표
        image_height: 이미지 높이
    
    Returns:
        위치 가중치 (0-1)
    """
    # 정규화된 Y 위치 (0-1)
    normalized_y = y / image_height if image_height > 0 else 0
    
    # F-패턴: 상단에 높은 가중치
    # Z-패턴: 상단과 중간에 높은 가중치
    if normalized_y < 0.2:
        # 상단 20%: 가장 높은 가중치
        return 1.0
    elif normalized_y < 0.4:
        # 상단 20-40%: 높은 가중치
        return 0.8
    elif normalized_y < 0.6:
        # 중간 40-60%: 중간 가중치
        return 0.6
    elif normalized_y < 0.8:
        # 하단 60-80%: 낮은 가중치
        return 0.4
    else:
        # 하단 80-100%: 가장 낮은 가중치
        return 0.2


def calculate_semantic_importance(label: str) -> float:
    """
    요소의 의미적 중요도를 계산합니다.
    
    Args:
        label: 요소의 라벨 (한글)
    
    Returns:
        의미적 중요도 (0-1)
    """
    label_lower = label.lower()
    
    # 높은 중요도 키워드
    high_importance_keywords = [
        '제품명', '상품명', '메인', '헤드라인', '가격', '할인', 
        '혜택', '특가', '무료', '배송', '구매', '버튼', 'CTA'
    ]
    
    # 중간 중요도 키워드
    medium_importance_keywords = [
        '설명', '특징', '장점', '리뷰', '평점', '이미지', '사진'
    ]
    
    for keyword in high_importance_keywords:
        if keyword in label_lower:
            return 1.0
    
    for keyword in medium_importance_keywords:
        if keyword in label_lower:
            return 0.7
    
    # 기본 중요도
    return 0.5


def generate_enhanced_heatmap(
    image_bgr: np.ndarray,
    points: List[Dict[str, Any]],
    use_visual_saliency: bool = True,
    use_text_density: bool = True,
    use_layout_pattern: bool = True,
    use_semantic_importance: bool = True
) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
    """
    순수 히트맵(열지도)만 생성합니다.
    점/선/번호는 프론트엔드에서 SVG로 렌더링합니다.
    
    Args:
        image_bgr: BGR 형식의 이미지
        points: 시선 포인트 리스트 (정규화된 좌표 0-1000)
        use_visual_saliency: 시각적 중요도 사용 여부
        use_text_density: 텍스트 밀도 사용 여부
        use_layout_pattern: 레이아웃 패턴 사용 여부
        use_semantic_importance: 의미적 중요도 사용 여부
    
    Returns:
        (히트맵 이미지 BGR, 필터링된 포인트 리스트)
    """
    height, width = image_bgr.shape[:2]
    
    # 1. 시각적 중요도 맵 계산
    visual_saliency_map = None
    if use_visual_saliency:
        visual_saliency_map = calculate_visual_saliency(image_bgr)
    
    # 2. 텍스트 밀도 맵 계산
    text_density_map = None
    if use_text_density:
        text_density_map = calculate_text_density(image_bgr)
    
    # 3. 시선 포인트 기반 히트맵 생성
    semantic_heatmap = np.zeros((height, width), dtype=np.float32)
    
    # Sigma: Gaussian blob의 확산 정도
    sigma = max(width, height) * 0.04
    
    xx, yy = np.meshgrid(np.arange(width), np.arange(height))
    
    filtered_points = []
    MARGIN = 10
    
    for pt in points:
        # 정규화된 좌표를 픽셀 좌표로 변환
        px = int((pt.get('x', 0) / 1000.0) * width)
        py = int((pt.get('y', 0) / 1000.0) * height)
        
        if px >= MARGIN and px <= width - MARGIN and py >= MARGIN and py <= height - MARGIN:
            # 기본 score
            base_score = pt.get('score', 1.0)
            
            # 의미적 중요도 가중치
            semantic_weight = 1.0
            if use_semantic_importance and 'label' in pt:
                semantic_weight = calculate_semantic_importance(pt['label'])
            
            # 레이아웃 패턴 가중치
            layout_weight = 1.0
            if use_layout_pattern:
                layout_weight = calculate_layout_weight(py, height)
            
            # 시각적 중요도 가중치
            visual_weight = 1.0
            if use_visual_saliency and visual_saliency_map is not None:
                # 포인트 주변의 시각적 중요도 평균
                y1 = max(0, py - 10)
                y2 = min(height, py + 10)
                x1 = max(0, px - 10)
                x2 = min(width, px + 10)
                visual_weight = np.mean(visual_saliency_map[y1:y2, x1:x2]) * 2.0
                visual_weight = min(1.0, visual_weight)  # 최대 1.0으로 제한
            
            # 텍스트 밀도 가중치
            text_weight = 1.0
            if use_text_density and text_density_map is not None:
                y1 = max(0, py - 10)
                y2 = min(height, py + 10)
                x1 = max(0, px - 10)
                x2 = min(width, px + 10)
                text_weight = np.mean(text_density_map[y1:y2, x1:x2]) * 1.5
                text_weight = min(1.0, text_weight)  # 최대 1.0으로 제한
            
            # 종합 가중치 계산
            combined_score = base_score * semantic_weight * layout_weight * (0.5 + 0.5 * visual_weight) * (0.7 + 0.3 * text_weight)
            
            # Gaussian blob 생성
            gaussian = np.exp(-((xx - px)**2 + (yy - py)**2) / (2 * sigma**2))
            semantic_heatmap += gaussian * combined_score
            
            filtered_points.append(pt)
    
    # 정규화
    if np.max(semantic_heatmap) > 0:
        semantic_heatmap /= np.max(semantic_heatmap)
    
    # 대비 강화 (Power Law)
    semantic_heatmap = cv2.pow(semantic_heatmap, 2)
    
    # uint8로 변환
    heatmap_uint8 = (semantic_heatmap * 255).astype(np.uint8)
    
    # 단계별 대비 적용 (그레이스케일 히트맵)
    stepped_heatmap = np.zeros_like(heatmap_uint8)
    stepped_heatmap[heatmap_uint8 < 50] = 0
    stepped_heatmap[(heatmap_uint8 >= 50) & (heatmap_uint8 < 180)] = 100
    stepped_heatmap[heatmap_uint8 >= 180] = 255
    
    # BGR로 변환 (순수 히트맵만, 점/선/번호 없음)
    heatmap_color = cv2.cvtColor(stepped_heatmap, cv2.COLOR_GRAY2BGR)
    
    # Hot 영역 윤곽선 그리기 (히트맵 자체의 시각적 효과)
    contours, _ = cv2.findContours(
        (heatmap_uint8 >= 180).astype(np.uint8),
        cv2.RETR_EXTERNAL,
        cv2.CHAIN_APPROX_SIMPLE
    )
    cv2.drawContours(heatmap_color, contours, -1, (255, 255, 255), 2)
    
    # 점/선/번호는 프론트엔드에서 SVG로 렌더링하므로 여기서는 생략
    
    return heatmap_color, filtered_points
