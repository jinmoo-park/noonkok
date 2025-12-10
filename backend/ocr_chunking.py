def chunk_image_for_ocr(image_np, chunk_height=1000, overlap=100):
    """
    Chunk image specifically for PaddleOCR processing
    
    Args:
        image_np: NumPy array (H, W, C) - already resized to 750px width
        chunk_height: Height of each chunk (default 1000px)
        overlap: Overlap between chunks (default 100px)
    
    Returns:
        List of (chunk_image, y_offset) tuples
    """
    height, width = image_np.shape[:2]
    chunks = []
    
    # If image is smaller than chunk_height, return as single chunk
    if height <= chunk_height:
        return [(image_np, 0)]
    
    y = 0
    while y < height:
        y_start = y
        y_end = min(y + chunk_height, height)
        
        # Extract chunk
        chunk = image_np[y_start:y_end, :, :]
        chunks.append((chunk, y_start))
        
        # Move to next chunk with overlap
        y += chunk_height - overlap
        
        if y_end >= height:
            break
    
    return chunks


def process_ocr_with_chunking(image_np):
    """
    Process OCR with chunking for long images
    
    Args:
        image_np: NumPy array (H, W, C) - 750px width image
    
    Returns:
        List of OCR boxes with coordinates mapped to original image
    """
    height, width = image_np.shape[:2]
    
    # Chunk image for OCR
    chunks = chunk_image_for_ocr(image_np, chunk_height=1000, overlap=100)
    
    print(f"PaddleOCR: Processing {len(chunks)} chunks...")
    
    all_ocr_boxes = []
    
    for i, (chunk_img, y_offset) in enumerate(chunks):
        print(f"  Chunk {i+1}/{len(chunks)}...")
        
        # Run OCR on chunk
        chunk_boxes = extract_text_boxes_with_paddleocr(chunk_img)
        
        # Map coordinates from chunk to original image
        for box in chunk_boxes:
            mapped_box = {
                'xmin': box['xmin'],
                'xmax': box['xmax'],
                'ymin': box['ymin'] + y_offset,
                'ymax': box['ymax'] + y_offset,
                'text': box['text'],
                'confidence': box['confidence']
            }
            all_ocr_boxes.append(mapped_box)
    
    # Remove duplicates in overlap regions
    all_ocr_boxes = remove_duplicate_ocr_boxes(all_ocr_boxes, overlap_threshold=50)
    
    return all_ocr_boxes


def remove_duplicate_ocr_boxes(boxes, overlap_threshold=50):
    """
    Remove duplicate OCR boxes from overlapping chunks
    
    Args:
        boxes: List of OCR boxes
        overlap_threshold: Distance threshold for considering boxes as duplicates
    
    Returns:
        Deduplicated list of boxes
    """
    if len(boxes) <= 1:
        return boxes
    
    # Sort by y position
    boxes_sorted = sorted(boxes, key=lambda b: b['ymin'])
    
    unique_boxes = []
    
    for box in boxes_sorted:
        is_duplicate = False
        
        for existing_box in unique_boxes:
            # Check if boxes are close enough to be duplicates
            y_diff = abs(box['ymin'] - existing_box['ymin'])
            x_diff = abs(box['xmin'] - existing_box['xmin'])
            
            # Same text and close position = duplicate
            if (box['text'] == existing_box['text'] and 
                y_diff < overlap_threshold and 
                x_diff < overlap_threshold):
                is_duplicate = True
                break
        
        if not is_duplicate:
            unique_boxes.append(box)
    
    return unique_boxes
