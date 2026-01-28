"""
좌표 변환 유틸리티
정규화된 좌표(0-1000)와 픽셀 좌표 간 변환을 단순화합니다.
"""
from typing import Dict, Any, List, Tuple


def normalize_coordinate(
    pixel_value: int,
    image_dimension: int
) -> float:
    """
    픽셀 좌표를 정규화된 좌표(0-1000)로 변환합니다.
    
    Args:
        pixel_value: 픽셀 좌표
        image_dimension: 이미지 크기 (너비 또는 높이)
    
    Returns:
        정규화된 좌표 (0-1000)
    """
    if image_dimension == 0:
        return 0.0
    return (pixel_value / image_dimension) * 1000.0


def denormalize_coordinate(
    normalized_value: float,
    image_dimension: int
) -> int:
    """
    정규화된 좌표(0-1000)를 픽셀 좌표로 변환합니다.
    
    Args:
        normalized_value: 정규화된 좌표 (0-1000)
        image_dimension: 이미지 크기 (너비 또는 높이)
    
    Returns:
        픽셀 좌표
    """
    return int((normalized_value / 1000.0) * image_dimension)


def convert_box_2d_to_pixel(
    box_2d_normalized: List[float],
    image_width: int,
    image_height: int
) -> List[int]:
    """
    정규화된 box_2d [ymin, xmin, ymax, xmax]를 픽셀 좌표로 변환합니다.
    
    Args:
        box_2d_normalized: 정규화된 box_2d [ymin, xmin, ymax, xmax] (0-1000)
        image_width: 이미지 너비
        image_height: 이미지 높이
    
    Returns:
        픽셀 좌표 box_2d [ymin, xmin, ymax, xmax]
    """
    ymin_norm, xmin_norm, ymax_norm, xmax_norm = box_2d_normalized
    
    ymin = denormalize_coordinate(ymin_norm, image_height)
    xmin = denormalize_coordinate(xmin_norm, image_width)
    ymax = denormalize_coordinate(ymax_norm, image_height)
    xmax = denormalize_coordinate(xmax_norm, image_width)
    
    return [ymin, xmin, ymax, xmax]


def convert_box_2d_to_normalized(
    box_2d_pixel: List[int],
    image_width: int,
    image_height: int
) -> List[float]:
    """
    픽셀 좌표 box_2d [ymin, xmin, ymax, xmax]를 정규화된 좌표로 변환합니다.
    
    Args:
        box_2d_pixel: 픽셀 좌표 box_2d [ymin, xmin, ymax, xmax]
        image_width: 이미지 너비
        image_height: 이미지 높이
    
    Returns:
        정규화된 box_2d [ymin, xmin, ymax, xmax] (0-1000)
    """
    ymin, xmin, ymax, xmax = box_2d_pixel
    
    ymin_norm = normalize_coordinate(ymin, image_height)
    xmin_norm = normalize_coordinate(xmin, image_width)
    ymax_norm = normalize_coordinate(ymax, image_height)
    xmax_norm = normalize_coordinate(xmax, image_width)
    
    return [ymin_norm, xmin_norm, ymax_norm, xmax_norm]


def convert_element_coordinates(
    element: Dict[str, Any],
    source_width: int,
    source_height: int,
    target_width: int,
    target_height: int,
    is_normalized: bool = True
) -> Dict[str, Any]:
    """
    요소의 좌표를 한 좌표계에서 다른 좌표계로 변환합니다.
    
    Args:
        element: 변환할 요소 (box_2d 포함)
        source_width: 소스 이미지 너비
        source_height: 소스 이미지 높이
        target_width: 타겟 이미지 너비
        target_height: 타겟 이미지 높이
        is_normalized: box_2d가 정규화된 좌표인지 여부 (기본값: True)
    
    Returns:
        변환된 요소
    """
    if 'box_2d' not in element:
        return element
    
    box = element['box_2d']
    if len(box) != 4:
        return element
    
    element_copy = element.copy()
    
    if is_normalized:
        # 정규화된 좌표를 픽셀 좌표로 변환
        pixel_box = convert_box_2d_to_pixel(box, source_width, source_height)
        
        # 픽셀 좌표를 스케일링
        scale_x = target_width / source_width
        scale_y = target_height / source_height
        
        ymin, xmin, ymax, xmax = pixel_box
        scaled_ymin = int(ymin * scale_y)
        scaled_xmin = int(xmin * scale_x)
        scaled_ymax = int(ymax * scale_y)
        scaled_xmax = int(xmax * scale_x)
        
        element_copy['box_2d'] = [scaled_ymin, scaled_xmin, scaled_ymax, scaled_xmax]
    else:
        # 픽셀 좌표를 직접 스케일링
        ymin, xmin, ymax, xmax = box
        
        scale_x = target_width / source_width
        scale_y = target_height / source_height
        
        scaled_ymin = int(ymin * scale_y)
        scaled_xmin = int(xmin * scale_x)
        scaled_ymax = int(ymax * scale_y)
        scaled_xmax = int(xmax * scale_x)
        
        element_copy['box_2d'] = [scaled_ymin, scaled_xmin, scaled_ymax, scaled_xmax]
    
    # 중심 좌표 재계산
    box_2d = element_copy['box_2d']
    element_copy['x'] = (box_2d[1] + box_2d[3]) // 2
    element_copy['y'] = (box_2d[0] + box_2d[2]) // 2
    
    return element_copy


def get_center_from_box_2d(box_2d: List[float]) -> Tuple[float, float]:
    """
    box_2d에서 중심 좌표를 계산합니다.
    
    Args:
        box_2d: [ymin, xmin, ymax, xmax] 형식의 박스
    
    Returns:
        (x, y) 중심 좌표
    """
    ymin, xmin, ymax, xmax = box_2d
    center_x = (xmin + xmax) / 2.0
    center_y = (ymin + ymax) / 2.0
    return center_x, center_y
