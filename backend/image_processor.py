"""
이미지 타일링 및 처리 유틸리티
긴 이미지를 타일로 분할하고, 좌표를 추적하며, 결과를 통합합니다.
"""
import numpy as np
import cv2
from PIL import Image
from typing import List, Tuple, Dict, Any
import io


class ImageTile:
    """이미지 타일과 관련 메타데이터"""
    def __init__(self, image: np.ndarray, y_offset: int, tile_height: int, 
                 original_width: int, original_height: int):
        self.image = image
        self.y_offset = y_offset  # 원본 이미지에서의 Y 시작 위치
        self.tile_height = tile_height
        self.tile_width = image.shape[1]
        self.original_width = original_width
        self.original_height = original_height
    
    @property
    def y_end(self) -> int:
        """타일의 끝 Y 좌표"""
        return self.y_offset + self.tile_height


def split_image_into_tiles(
    image_np: np.ndarray,
    max_tile_height: int = 3500,
    target_width: int = 750,
    overlap: int = 0
) -> List[ImageTile]:
    """
    이미지를 타일로 분할합니다.
    
    Args:
        image_np: 원본 이미지 (numpy array, RGB)
        max_tile_height: 각 타일의 최대 높이 (기본값: 3500px)
        target_width: 타일의 목표 너비 (기본값: 750px)
        overlap: 타일 간 겹침 영역 (기본값: 0px)
    
    Returns:
        ImageTile 객체 리스트
    """
    original_height, original_width = image_np.shape[:2]
    
    # 원본 이미지를 target_width로 리사이즈
    scale_ratio = target_width / original_width
    target_height = int(original_height * scale_ratio)
    
    # 리사이즈된 이미지 생성
    image_bgr = cv2.cvtColor(image_np, cv2.COLOR_RGB2BGR)
    resized_bgr = cv2.resize(image_bgr, (target_width, target_height))
    resized_rgb = cv2.cvtColor(resized_bgr, cv2.COLOR_BGR2RGB)
    
    # 이미지가 타일 크기보다 작으면 그대로 반환
    if target_height <= max_tile_height:
        return [ImageTile(
            image=resized_rgb,
            y_offset=0,
            tile_height=target_height,
            original_width=target_width,
            original_height=target_height
        )]
    
    # 타일로 분할 (overlap 적용)
    tiles = []
    y_start = 0
    step = max_tile_height - overlap  # 겹침을 고려한 이동 거리
    
    while y_start < target_height:
        y_end = min(y_start + max_tile_height, target_height)
        tile_image = resized_rgb[y_start:y_end, :]
        
        tiles.append(ImageTile(
            image=tile_image,
            y_offset=y_start,
            tile_height=tile_image.shape[0],
            original_width=target_width,
            original_height=target_height
        ))
        
        # 마지막 타일이면 종료
        if y_end >= target_height:
            break
        
        y_start += step
    
    return tiles


def prepare_tile_for_api(
    tile: ImageTile,
    max_api_height: int = 4000,
    jpeg_quality: int = 85
) -> Tuple[bytes, str, int, int]:
    """
    타일을 Gemini API에 전송할 수 있는 형식으로 준비합니다.
    
    Args:
        tile: ImageTile 객체
        max_api_height: API 전송용 최대 높이
        jpeg_quality: JPEG 압축 품질
    
    Returns:
        (이미지 바이트, MIME 타입, API 이미지 너비, API 이미지 높이)
    """
    tile_height, tile_width = tile.image.shape[:2]
    
    # API 크기 제한 확인
    if tile_height > max_api_height:
        api_scale = max_api_height / tile_height
        api_width = int(tile_width * api_scale)
        api_height = max_api_height
        api_image_bgr = cv2.resize(
            cv2.cvtColor(tile.image, cv2.COLOR_RGB2BGR),
            (api_width, api_height)
        )
    else:
        api_width = tile_width
        api_height = tile_height
        api_image_bgr = cv2.cvtColor(tile.image, cv2.COLOR_RGB2BGR)
    
    # JPEG 인코딩
    encode_params = [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality]
    is_success, buffer = cv2.imencode(".jpg", api_image_bgr, encode_params)
    
    if not is_success:
        # JPEG 실패 시 PNG로 대체
        is_success, buffer = cv2.imencode(".png", api_image_bgr)
        mime_type = "image/png"
    else:
        mime_type = "image/jpeg"
    
    img_bytes = buffer.tobytes()
    return img_bytes, mime_type, api_width, api_height


def convert_normalized_to_pixel(
    normalized_x: float,
    normalized_y: float,
    image_width: int,
    image_height: int
) -> Tuple[int, int]:
    """
    정규화된 좌표(0-1000)를 픽셀 좌표로 변환합니다.
    
    Args:
        normalized_x: 정규화된 X 좌표 (0-1000)
        normalized_y: 정규화된 Y 좌표 (0-1000)
        image_width: 이미지 너비
        image_height: 이미지 높이
    
    Returns:
        (픽셀 X, 픽셀 Y)
    """
    pixel_x = int((normalized_x / 1000.0) * image_width)
    pixel_y = int((normalized_y / 1000.0) * image_height)
    return pixel_x, pixel_y


def convert_tile_coordinates_to_original(
    element: Dict[str, Any],
    tile: ImageTile,
    api_width: int,
    api_height: int,
    total_image_width: int,
    total_image_height: int
) -> Dict[str, Any]:
    """
    Gemini가 반환한 좌표를 전체 이미지 좌표로 변환합니다.
    
    좌표 변환 흐름:
    1. Gemini는 API 이미지(api_width x api_height) 기준 정규화 좌표(0-1000) 반환
    2. 정규화 좌표 → API 이미지 픽셀 좌표
    3. API 이미지 픽셀 좌표 → 타일 이미지 픽셀 좌표 (API 리사이즈 보정)
    4. 타일 픽셀 좌표 + Y 오프셋 → 전체 이미지 좌표
    
    Args:
        element: Gemini API에서 반환된 요소 (box_2d: 정규화 좌표 0-1000)
        tile: ImageTile 객체
        api_width: API에 전송된 이미지 너비
        api_height: API에 전송된 이미지 높이
        total_image_width: 전체 이미지 너비 (리사이즈된 이미지 기준)
        total_image_height: 전체 이미지 높이 (리사이즈된 이미지 기준)
    
    Returns:
        전체 이미지 좌표계로 변환된 요소
    """
    if 'box_2d' not in element:
        return element
    
    box = element['box_2d']
    ymin_norm, xmin_norm, ymax_norm, xmax_norm = box
    
    # 1단계: 정규화 좌표(0-1000)를 API 이미지 픽셀 좌표로 변환
    api_xmin = (xmin_norm / 1000.0) * api_width
    api_ymin = (ymin_norm / 1000.0) * api_height
    api_xmax = (xmax_norm / 1000.0) * api_width
    api_ymax = (ymax_norm / 1000.0) * api_height
    
    # 2단계: API 이미지 좌표를 타일 이미지 좌표로 변환 (API 리사이즈 보정)
    # API 이미지가 타일을 리사이즈한 것이므로 스케일 역변환 필요
    # 타일은 최대 2500px이므로 API 리사이즈(4000px 제한)는 발생하지 않지만,
    # 정수 변환 등으로 인한 미세한 차이가 있을 수 있으므로 정확한 스케일 계산
    scale_x = tile.tile_width / api_width if api_width > 0 else 1.0
    scale_y = tile.tile_height / api_height if api_height > 0 else 1.0
    
    # 2단계: API 픽셀 좌표를 타일 픽셀 좌표로 변환
    tile_xmin = api_xmin * scale_x
    tile_ymin = api_ymin * scale_y
    tile_xmax = api_xmax * scale_x
    tile_ymax = api_ymax * scale_y
    
    # 3단계: 타일 좌표를 전체 이미지 좌표로 변환 (Y 오프셋 추가)
    final_xmin = int(tile_xmin)
    final_xmax = int(tile_xmax)
    final_ymin = int(tile_ymin + tile.y_offset)
    final_ymax = int(tile_ymax + tile.y_offset)
    
    # 4단계: 범위 검증 및 보정
    final_xmin = max(0, min(final_xmin, total_image_width - 1))
    final_xmax = max(final_xmin + 1, min(final_xmax, total_image_width))
    final_ymin = max(0, min(final_ymin, total_image_height - 1))
    final_ymax = max(final_ymin + 1, min(final_ymax, total_image_height))
    
    # 변환된 좌표로 업데이트
    element_copy = element.copy()
    element_copy['box_2d'] = [final_ymin, final_xmin, final_ymax, final_xmax]
    
    # 중심 좌표 계산
    element_copy['x'] = (final_xmin + final_xmax) // 2
    element_copy['y'] = (final_ymin + final_ymax) // 2
    
    # 디버그 플래그 제거 (다음 변환을 위해)
    if '_debug_logged' in element_copy:
        del element_copy['_debug_logged']
    
    return element_copy


def merge_tile_results(
    all_tile_results: List[List[Dict[str, Any]]],
    original_width: int,
    original_height: int
) -> List[Dict[str, Any]]:
    """
    여러 타일의 결과를 원본 좌표계로 통합합니다.
    
    Args:
        all_tile_results: 각 타일의 결과 리스트 (리스트의 리스트)
        original_width: 원본 이미지 너비
        original_height: 원본 이미지 높이
    
    Returns:
        통합된 요소 리스트 (Y 좌표 기준 정렬)
    """
    merged = []
    
    for tile_results in all_tile_results:
        merged.extend(tile_results)
    
    # Y 좌표 기준으로 정렬
    merged.sort(key=lambda elem: elem.get('y', 0))
    
    return merged


def validate_coordinates(
    element: Dict[str, Any],
    image_width: int,
    image_height: int
) -> Dict[str, Any]:
    """
    좌표가 이미지 범위 내에 있는지 검증하고 보정합니다.
    
    Args:
        element: 검증할 요소
        image_width: 이미지 너비
        image_height: 이미지 높이
    
    Returns:
        검증 및 보정된 요소
    """
    if 'box_2d' not in element:
        return element
    
    box = element['box_2d']
    if len(box) != 4:
        return element
    
    ymin, xmin, ymax, xmax = box
    
    # 범위 검증 및 보정
    ymin = max(0, min(ymin, image_height - 1))
    xmin = max(0, min(xmin, image_width - 1))
    ymax = max(ymin + 1, min(ymax, image_height))
    xmax = max(xmin + 1, min(xmax, image_width))
    
    element_copy = element.copy()
    element_copy['box_2d'] = [ymin, xmin, ymax, xmax]
    
    # 중심 좌표 재계산
    element_copy['x'] = (xmin + xmax) // 2
    element_copy['y'] = (ymin + ymax) // 2
    
    return element_copy
