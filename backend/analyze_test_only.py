@app.post("/analyze")
async def analyze_image(file: UploadFile = File(...)):
    """
    임시 테스트 버전: PaddleOCR만 실행
    """
    try:
        print("=" * 50)
        print("PaddleOCR 테스트 모드")
        print("=" * 50)
        
        # 1. 이미지 로드 및 전처리
        contents = await file.read()
        pil_image = Image.open(io.BytesIO(contents)).convert("RGB")
        image_np = np.array(pil_image)
        
        original_height, original_width = image_np.shape[:2]
        
        # 리사이징 (750px)
        target_width = 750
        scale_ratio = target_width / original_width
        target_height = int(original_height * scale_ratio)
        
        print(f"이미지: {original_width}x{original_height} → {target_width}x{target_height}")
        
        image_bgr = cv2.cvtColor(image_np, cv2.COLOR_RGB2BGR)
        resized_image_bgr = cv2.resize(image_bgr, (target_width, target_height))
        resized_image_np = cv2.cvtColor(resized_image_bgr, cv2.COLOR_BGR2RGB)
        
        # ===== PaddleOCR만 실행 =====
        print("\nPaddleOCR 실행 중...")
        ocr_boxes = process_ocr_with_chunking(resized_image_np, chunk_height=2000, overlap=300)
        print(f"검출: {len(ocr_boxes)}개 텍스트")
        
        # 결과 출력
        print("\n검출된 텍스트 (처음 20개):")
        for i, box in enumerate(ocr_boxes[:20]):
            print(f"{i+1}. '{box['text']}' @ ({box['xmin']},{box['ymin']})")
        
        # 시각화
        vis_image = resized_image_bgr.copy()
        for box in ocr_boxes:
            cv2.rectangle(vis_image, 
                         (box['xmin'], box['ymin']), 
                         (box['xmax'], box['ymax']), 
                         (0, 255, 0), 2)
        
        _, buffer = cv2.imencode('.jpg', vis_image)
        vis_base64 = base64.b64encode(buffer).decode('utf-8')
        
        # ===== Gemini 및 히트맵 비활성화 =====
        # (테스트 후 다시 활성화 필요)
        
        return JSONResponse(content={
            "heatmap_image": f"data:image/jpeg;base64,{vis_base64}",
            "saliency_points": [],  # 빈 배열
            "analysis": {
                "title": "PaddleOCR 테스트",
                "score": 100,
                "issues": [],
                "suggestions": []
            },
            "ocr_test": {
                "total_boxes": len(ocr_boxes),
                "boxes": ocr_boxes[:50]  # 처음 50개만
            }
        })

    except Exception as e:
        print(f"\n에러: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
