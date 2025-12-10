import cv2
import numpy as np
import easyocr
import os
import torch

# ==========================================
# 1. EasyOCR 모델 초기화
# ==========================================
print(">>> [1] EasyOCR 모델 로딩 중...")

# GPU 사용 가능 여부 확인
use_gpu = torch.cuda.is_available()
print(f"   - GPU 사용 여부: {use_gpu}")

# ['ko', 'en']: 한국어와 영어를 같이 인식하도록 설정
reader = easyocr.Reader(['ko', 'en'], gpu=use_gpu)

print(">>> 모델 로딩 완료!")

# ==========================================
# 2. 이미지 처리 및 OCR 수행 함수
# ==========================================
def process_image_with_easyocr(image_path, output_path="result_easyocr.jpg"):
    print(f"\n>>> [2] 이미지 분석 시작: {image_path}")
    
    # --- [A] 이미지 로드 (한글 경로 호환) ---
    if not os.path.exists(image_path):
        print("   에러: 파일이 존재하지 않습니다.")
        return

    img_array = np.fromfile(image_path, np.uint8)
    original_img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
    
    if original_img is None:
        print("   에러: 이미지를 읽을 수 없습니다.")
        return

    # --- [B] 리사이징 (폭 750px 고정) ---
    h, w = original_img.shape[:2]
    target_width = 750
    ratio = target_width / w
    target_height = int(h * ratio)
    
    print(f"   - 리사이징: {w}x{h} -> {target_width}x{target_height}")
    resized_img = cv2.resize(original_img, (target_width, target_height))
    
    # 시각화용 이미지 복사
    viz_img = resized_img.copy()

    # --- [C] 청킹 (Chunking) 설정 ---
    # EasyOCR은 무거울 수 있으므로 청크 크기를 적절히 조절 (2000px)
    chunk_height = 2000
    overlap = 200
    y = 0
    total_boxes = 0

    print("   - OCR 분석 진행 중...")

    while y < target_height:
        y_end = min(y + chunk_height, target_height)
        
        # 이미지 자르기
        chunk = resized_img[y:y_end, :]
        
# --- [D] OCR 수행 (튜닝된 파라미터 적용) ---
        try:
            # 튜닝 포인트: 놓치는 글자를 잡기 위해 민감도를 높이고 이미지를 확대
            results = reader.readtext(
                chunk, 
                detail=1,
                
                # [1] 글자 확신도 기준 낮춤 (희미한 글자 포착)
                text_threshold=0.5,  # (기본 0.7)
                
                # [2] 텍스트 영역 점수 기준 낮춤 (배경 복잡한 글자 포착)
                low_text=0.3,        # (기본 0.4)
                
                # [3] 자간 연결 기준 조절 (뚝뚝 끊긴 글자 연결)
                link_threshold=0.2,  # (기본 0.4)
                
                # [4] 이미지 확대 비율 (작은 글씨 포착에 결정적!)
                # 속도가 너무 느리면 1.3 정도로 줄이세요.
                mag_ratio=1.5,       # (기본 1.0)
                
                # [5] 대비 조절 (회색 글자 잘 보이게)
                contrast_ths=0.1,    # 대비 임계값
                adjust_contrast=0.5  # 대비 증가 (0.0~1.0)
            )
        except Exception as e:
            print(f"   ! 청크 에러 발생: {e}")
            results = []

        # --- [E] 결과 파싱 ---
        for (bbox, text, prob) in results:
            # 파라미터를 낮췄으므로, 노이즈(이상한 특수문자 등)가 섞일 수 있습니다.
            # 확률 컷을 0.3~0.4 정도로 낮게 잡아서 일단 다 봅니다.
            if prob < 0.35: 
                continue
            
            # (이하 시각화 코드는 동일)
            adjusted_box = []
            for (pt_x, pt_y) in bbox:
                adjusted_box.append([int(pt_x), int(pt_y + y)])
            
            pts = np.array(adjusted_box, np.int32).reshape((-1, 1, 2))
            cv2.polylines(viz_img, [pts], True, (0, 255, 0), 2)
            
            # [디버깅] 놓친 글자가 뭔지 보려면 텍스트도 그려보세요 (필요시 주석 해제)
            # cv2.putText(viz_img, f"{prob:.2f}", (adjusted_box[0][0], adjusted_box[0][1]), 
            #             cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 0), 1)

            total_boxes += 1
            
            # --- [F] 시각화 (초록색 박스) ---
            pts = np.array(adjusted_box, np.int32).reshape((-1, 1, 2))
            cv2.polylines(viz_img, [pts], True, (0, 255, 0), 2)
            
            total_boxes += 1

        # 진행률 표시
        if y_end % 4000 == 0 or y_end >= target_height:
            progress = int((y_end / target_height) * 100)
            print(f"     -> {progress}% 완료 (누적 {total_boxes}개 검출)")

        if y_end >= target_height:
            break
            
        # 다음 청크로 이동
        y += (chunk_height - overlap)

    # --- [G] 결과 저장 ---
    cv2.imwrite(output_path, viz_img)
    print(f"\n>>> [3] 분석 완료")
    print(f"   - 총 검출된 텍스트 박스: {total_boxes}개")
    print(f"   - 결과 이미지 저장됨: {output_path}")

# ==========================================
# 실행 부분
# ==========================================
if __name__ == "__main__":
    # 테스트할 이미지 파일명 (같은 폴더에 있어야 함)
    TARGET_IMAGE = "test_image.jpg" 
    
    process_image_with_easyocr(TARGET_IMAGE)