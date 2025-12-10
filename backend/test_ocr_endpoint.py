@app.post("/test-ocr")
async def test_ocr(file: UploadFile = File(...)):
    """
    PaddleOCR 단독 테스트 엔드포인트
    """
    try:
        print("=" * 50)
        print("PaddleOCR 테스트 시작")
        print("=" * 50)
        
        # 이미지 로드
        contents = await file.read()
        pil_image = Image.open(io.BytesIO(contents)).convert("RGB")
        image_np = np.array(pil_image)
        
        original_height, original_width = image_np.shape[:2]
        
        # 750px로 리사이징
        target_width = 750
        scale_ratio = target_width / original_width
        target_height = int(original_height * scale_ratio)
        
        print(f"이미지 크기: {original_width}x{original_height} → {target_width}x{target_height}")
        
        image_bgr = cv2.cvtColor(image_np, cv2.COLOR_RGB2BGR)
        resized_image_bgr = cv2.resize(image_bgr, (target_width, target_height))
        resized_image_np = cv2.cvtColor(resized_image_bgr, cv2.COLOR_BGR2RGB)
        
        # PaddleOCR 실행 (청킹 적용)
        print("\nPaddleOCR 청킹 처리 시작...")
        ocr_boxes = process_ocr_with_chunking(resized_image_np, chunk_height=2000, overlap=300)
        
        print(f"\n총 {len(ocr_boxes)}개 텍스트 박스 검출")
        print("=" * 50)
        
        # 결과 출력 (처음 10개만)
        print("\n검출된 텍스트 (처음 10개):")
        for i, box in enumerate(ocr_boxes[:10]):
            print(f"{i+1}. '{box['text']}' - 좌표: ({box['xmin']}, {box['ymin']}) ~ ({box['xmax']}, {box['ymax']}) - 신뢰도: {box['confidence']:.2f}")
        
        if len(ocr_boxes) > 10:
            print(f"... 외 {len(ocr_boxes) - 10}개")
        
        # 시각화: OCR 박스를 이미지에 그리기
        vis_image = resized_image_bgr.copy()
        for box in ocr_boxes:
            cv2.rectangle(vis_image, 
                         (box['xmin'], box['ymin']), 
                         (box['xmax'], box['ymax']), 
                         (0, 255, 0), 2)
            # 텍스트 표시 (작게)
            cv2.putText(vis_image, box['text'][:10], 
                       (box['xmin'], box['ymin']-5), 
                       cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)
        
        # Base64 인코딩
        _, buffer = cv2.imencode('.jpg', vis_image)
        vis_base64 = base64.b64encode(buffer).decode('utf-8')
        
        return JSONResponse(content={
            "success": True,
            "total_boxes": len(ocr_boxes),
            "boxes": ocr_boxes,
            "visualization": f"data:image/jpeg;base64,{vis_base64}",
            "message": "PaddleOCR 테스트 성공!"
        })
        
    except Exception as e:
        print(f"\nPaddleOCR 테스트 실패: {e}")
        traceback.print_exc()
        return JSONResponse(content={
            "success": False,
            "error": str(e),
            "message": "PaddleOCR 테스트 실패"
        }, status_code=500)
