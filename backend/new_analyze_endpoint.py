# New /analyze endpoint with chunked processing
# This will replace the existing endpoint

@app.post("/analyze")
async def analyze_image(file: UploadFile = File(...)):
    client = get_gemini_client()
    
    # Stage 1: Image preprocessing
    print("이미지 전처리 중...")
    contents = await file.read()
    pil_image = Image.open(io.BytesIO(contents)).convert("RGB")
    image_np = np.array(pil_image)
    image_bgr = cv2.cvtColor(image_np, cv2.COLOR_RGB2BGR)
    img_height, img_width = image_bgr.shape[:2]
    
    # Stage 2: Chunk image
    print("이미지 분할 중...")
    chunks = chunk_image_with_overlap(image_np, chunk_height=1000, overlap=200)
    print(f"이미지 분할 중... ({len(chunks)}개 조각)")
    
    try:
        # Stage 3: Process each chunk
        all_elements = []
        previous_chunk_summary = None
        
        for i, (chunk_img, y_offset) in enumerate(chunks):
            print(f"조각 {i+1}/{len(chunks)} 분석 중...")
            chunk_height = chunk_img.shape[0]
            chunk_width = chunk_img.shape[1]
            
            # Convert chunk to bytes for Gemini
            chunk_pil = Image.fromarray(chunk_img)
            chunk_buffer = io.BytesIO()
            chunk_pil.save(chunk_buffer, format='PNG')
            chunk_bytes = chunk_buffer.getvalue()
            
            # Build context-aware prompt
            context_info = ""
            if i > 0 and previous_chunk_summary:
                context_info = f"""
    
    **중요: 이전 조각과의 연속성**
    이 조각은 긴 상세페이지의 일부입니다 (조각 {i+1}/{len(chunks)}).
    이전 조각의 마지막 요소: {previous_chunk_summary}
    이 조각의 요소들은 이전 조각에서 자연스럽게 이어져야 합니다.
    """
            
            # Integrated prompt: element detection + analysis
            chunk_prompt = f"""당신은 이커머스 상세페이지의 시선 추적(Eye-Tracking) 전문가입니다.
    
    **이미지 정보**:
    - 조각 크기: {chunk_width}px (가로) × {chunk_height}px (세로)
    - 전체 이미지에서 위치: 조각 {i+1}/{len(chunks)}
    {context_info}
    
    이 이미지 조각을 분석하여 고객의 시선이 멈추는 **주요 시각 요소**를 탐지하세요.
    
    **요소 탐지 요구사항**:
    - **10개 정도의 주요 요소**를 탐지하세요 (가장 중요한 것들만)
    - 요소 타입: 텍스트, 이미지, 아이콘, 그래픽, 배지
    - 위에서 아래로 순서대로 나열
    
    **각 요소 정보**:
    - type: "text", "image", "icon", "graphic", "badge"
    - box_2d: [ymin, xmin, ymax, xmax] (0-1000 정규화)
    - label: 실제 보이는 내용 (한국어)
    - score: 0.0-1.0 (시선을 끄는 정도)
    - drop_off_risk: "High", "Medium", "Low"
    - drop_off_reason: 이탈 위험 이유 (한국어)
    
    **전체 페이지 분석** (마지막 조각인 경우만):
    {"- 이 조각은 마지막 조각입니다. 전체 페이지에 대한 분석을 포함하세요." if i == len(chunks) - 1 else "- 이 조각은 중간 조각입니다. 전체 분석은 생략하세요."}
    
    JSON 형식:
    {{
        "points": [
            {{"type": "text", "box_2d": [10, 400, 50, 600], "label": "제목", "score": 0.9, "drop_off_risk": "Low", "drop_off_reason": "명확함"}}
        ],
        "analysis": {{"title": "제품명", "category": "카테고리", "score": 85, "flow_analysis": "분석", "issues": ["문제1"], "suggestions": ["제안1"]}}
    }}
    
    {"analysis는 필수입니다." if i == len(chunks) - 1 else "analysis는 null로 설정하세요."}
    """
            
            # Call Gemini (integrated: detection + analysis)
            response = client.models.generate_content(
                model="gemini-3-pro-preview",
                contents=[
                    types.Part.from_bytes(data=chunk_bytes, mime_type="image/png"),
                    chunk_prompt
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
            
            chunk_data = extract_json_from_text(response_text)
            chunk_elements = chunk_data.get("points", [])
            
            # Map coordinates to original image
            mapped_elements = map_chunk_coordinates_to_original(
                chunk_elements, y_offset, chunk_height, img_height
            )
            
            all_elements.extend(mapped_elements)
            
            # Save summary for next chunk context
            if chunk_elements:
                last_elem = chunk_elements[-1]
                previous_chunk_summary = f"{last_elem.get('type', 'unknown')}: {last_elem.get('label', 'unknown')}"
            
            # Save analysis from last chunk
            if i == len(chunks) - 1:
                final_analysis = chunk_data.get("analysis", {})
        
        # Stage 4: Extract text coordinates with OCR
        print("텍스트 좌표 추출 중...")
        ocr_boxes = extract_text_boxes_with_paddleocr(image_np)
        print(f"PaddleOCR found {len(ocr_boxes)} text boxes")
        
        # Stage 5: Refine coordinates
        print("좌표 교정 중...")
        # Convert all_elements coordinates from normalized to pixel for refinement
        for elem in all_elements:
            if 'box_2d' in elem:
                box = elem['box_2d']
                elem['y'] = int((box[0] + box[2]) / 2 * img_height / 1000)
                elem['x'] = int((box[1] + box[3]) / 2 * img_width / 1000)
            elif 'x' not in elem or 'y' not in elem:
                elem['x'] = img_width // 2
                elem['y'] = img_height // 2
        
        refined_points = refine_coordinates(all_elements, ocr_boxes)
        refined_points.sort(key=lambda p: p.get('y', 0))
        
        # Stage 6: Generate heatmap
        print("히트맵 생성 중...")
        heatmap_bgr, filtered_points = generate_heatmap_from_points(image_bgr, refined_points)
        
        # Final overlay
        overlay = cv2.addWeighted(image_bgr, 0.3, heatmap_bgr, 0.7, 0)
        _, buffer = cv2.imencode('.jpg', overlay)
        overlay_base64 = base64.b64encode(buffer).decode('utf-8')
        
        print("분석 완료")
        
        return JSONResponse(content={
            "heatmap_image": f"data:image/jpeg;base64,{overlay_base64}",
            "saliency_points": filtered_points,
            "analysis": final_analysis
        })
    
    except Exception as e:
        print(f"Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
