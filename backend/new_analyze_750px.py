@app.post("/analyze")
async def analyze_image(file: UploadFile = File(...)):
    client = get_gemini_client()
    
    print("이미지 전처리 중...")
    contents = await file.read()
    pil_image = Image.open(io.BytesIO(contents)).convert("RGB")
    image_np = np.array(pil_image)
    image_bgr = cv2.cvtColor(image_np, cv2.COLOR_RGB2BGR)
    original_height, original_width = image_bgr.shape[:2]
    
    # Resize to 750px width (matching frontend display)
    target_width = 750
    aspect_ratio = original_height / original_width
    target_height = int(target_width * aspect_ratio)
    
    print(f"이미지 리사이징: {original_width}x{original_height} → {target_width}x{target_height}")
    
    # Resize for Gemini processing
    resized_image_np = cv2.resize(image_np, (target_width, target_height))
    resized_image_bgr = cv2.cvtColor(resized_image_np, cv2.COLOR_RGB2BGR)
    
    # Convert resized image to bytes for Gemini
    resized_pil = Image.fromarray(resized_image_np)
    img_buffer = io.BytesIO()
    resized_pil.save(img_buffer, format='PNG')
    img_bytes = img_buffer.getvalue()
    
    try:
        # Integrated Gemini call: element detection + analysis
        print("AI 분석 중...")
        
        integrated_prompt = f"""당신은 이커머스 상세페이지의 시선 추적(Eye-Tracking) 전문가입니다.

**이미지 정보**:
- 이미지 크기: {target_width}px (가로) × {target_height}px (세로)

이 이미지를 분석하여 고객의 시선이 멈추는 **주요 시각 요소**를 탐지하고, 전체 페이지를 분석하세요.

**요소 탐지 요구사항**:
- **20-30개의 주요 요소**를 탐지하세요
- 요소 타입: 텍스트, 이미지, 아이콘, 그래픽, 배지
- 위에서 아래로 순서대로 나열

**좌표 형식 (중요!)**:
- **픽셀 좌표**로 반환하세요 (정규화 X)
- box_2d: [ymin, xmin, ymax, xmax] (픽셀 단위)
- x 범위: 0 ~ {target_width}
- y 범위: 0 ~ {target_height}

**각 요소 정보**:
- type: "text", "image", "icon", "graphic", "badge"
- box_2d: [ymin, xmin, ymax, xmax] (픽셀 좌표)
- label: 실제 보이는 내용 (한국어)
- score: 0.0-1.0 (시선을 끄는 정도)
- drop_off_risk: "High", "Medium", "Low"
- drop_off_reason: 이탈 위험 이유 (한국어)

**전체 페이지 분석**:
- title: 제품명 (한국어)
- category: 카테고리 (한국어)
- score: 전체 점수 (0-100)
- flow_analysis: 시선 흐름 분석 (한국어)
- issues: 문제점 리스트 (한국어)
- suggestions: 개선 제안 리스트 (한국어)

JSON 형식:
{{
    "points": [
        {{"type": "text", "box_2d": [50, 200, 80, 550], "label": "제목", "score": 0.9, "drop_off_risk": "Low", "drop_off_reason": "명확함"}}
    ],
    "analysis": {{
        "title": "제품명",
        "category": "카테고리",
        "score": 85,
        "flow_analysis": "시선 흐름 분석",
        "issues": ["문제1", "문제2"],
        "suggestions": ["제안1", "제안2"]
    }}
}}

모든 필드를 반드시 포함하세요.
"""
        
        response = client.models.generate_content(
            model="gemini-3-pro-preview",
            contents=[
                types.Part.from_bytes(data=img_bytes, mime_type="image/png"),
                integrated_prompt
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json"
            )
        )
        
        response_text = ""
        if hasattr(response, 'text') and response.text:
            response_text = response.text
        elif hasattr(response, 'candidates') and response.candidates:
            parts = response.candidates[0].content.parts
            for part in parts:
                if hasattr(part, 'text') and part.text:
                    response_text += part.text
        
        result_data = extract_json_from_text(response_text)
        gemini_elements = result_data.get("points", [])
        analysis_result = result_data.get("analysis", {})
        
        print(f"Gemini detected {len(gemini_elements)} elements")
        
        # Convert box_2d pixel coordinates to center points
        for elem in gemini_elements:
            if 'box_2d' in elem:
                box = elem['box_2d']
                # box_2d: [ymin, xmin, ymax, xmax] in pixels
                elem['x'] = int((box[1] + box[3]) / 2)  # center x
                elem['y'] = int((box[0] + box[2]) / 2)  # center y
            elif 'x' not in elem or 'y' not in elem:
                elem['x'] = target_width // 2
                elem['y'] = target_height // 2
        
        # Extract text coordinates with PaddleOCR (on resized image)
        print("텍스트 좌표 추출 중...")
        ocr_boxes = extract_text_boxes_with_paddleocr(resized_image_np)
        print(f"PaddleOCR found {len(ocr_boxes)} text boxes")
        
        # Refine coordinates
        print("좌표 교정 중...")
        refined_points = refine_coordinates(gemini_elements, ocr_boxes)
        refined_points.sort(key=lambda p: p.get('y', 0))
        
        # Generate heatmap
        print("히트맵 생성 중...")
        
        # Convert pixel coordinates to normalized (0-1000) for heatmap generation
        for pt in refined_points:
            pt['x'] = int(pt['x'] * 1000 / target_width)
            pt['y'] = int(pt['y'] * 1000 / target_height)
        
        heatmap_bgr, filtered_points = generate_heatmap_from_points(resized_image_bgr, refined_points)
        
        # Final overlay
        overlay = cv2.addWeighted(resized_image_bgr, 0.3, heatmap_bgr, 0.7, 0)
        _, buffer = cv2.imencode('.jpg', overlay)
        overlay_base64 = base64.b64encode(buffer).decode('utf-8')
        
        print("분석 완료")
        
        return JSONResponse(content={
            "heatmap_image": f"data:image/jpeg;base64,{overlay_base64}",
            "saliency_points": filtered_points,
            "analysis": analysis_result
        })
    
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
