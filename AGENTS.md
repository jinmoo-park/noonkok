# AGENTS.md - AI Assistant Guidelines for noonkok

> AI Eye-Tracking Analysis Service for e-commerce product pages (Korean: "눈콕")

## Project Overview

Full-stack application: Next.js 15 frontend + FastAPI Python backend.
Analyzes product detail page images using Google Gemini Vision API to predict customer attention patterns and drop-off risks.

## Quick Reference

### Commands

```bash
# Frontend (Next.js)
npm run dev      # Start dev server on port 5000
npm run build    # Production build
npm run start    # Start production server on port 5000

# Backend (FastAPI/Python)
cd backend
python main.py   # Start on port 8080 (or $env:PORT=8081 on Windows)

# Backend dependencies
cd backend
pip install -r requirements.txt
```

### No Testing Framework Configured

This project does not have a testing framework set up. No test commands available.

### Ports & API (로컬 vs Cloud Run)

| 환경 | Next.js | FastAPI | 프론트 API |
|------|---------|---------|------------|
| **로컬** | 5000 (dev/start) | 8080 | `NEXT_PUBLIC_API_URL` 미설정 → `/api` (동일 오리진) |
| **Cloud Run** | 8080 (PORT) | 8081 (내부) | `/api` |

- 프론트는 `/api` 사용 권장. Next API 라우트(`/api/analyze`)가 백엔드로 프록시.
- API 라우트가 호출하는 백엔드 주소: `FASTAPI_PORT` (로컬 기본 8080, Cloud Run 8081).
- Cloud Run 배포 시 `FASTAPI_PORT=8081` 설정됨 (deploy/cloudbuild).

## Tech Stack

### Frontend
- **Framework**: Next.js 15 (App Router)
- **Language**: TypeScript 5.7
- **Styling**: Tailwind CSS v4 (beta), Pretendard font
- **Animation**: Framer Motion
- **State**: React hooks (no external state management)

### Backend
- **Framework**: FastAPI (Python 3.11+)
- **AI**: Google Gemini API (`google-genai`)
- **Image Processing**: OpenCV, Pillow, NumPy, SciPy
- **Async**: asyncio with ThreadPoolExecutor for parallel tile processing

## Project Structure

```
noonkok/
├── app/                      # Next.js App Router
│   ├── page.tsx             # Main upload & results page
│   ├── layout.tsx           # Root layout
│   ├── globals.css          # Global styles (Tailwind)
│   ├── api/analyze/route.ts # API proxy to backend
│   └── components/          # React components
│       └── UploadMinimal.tsx
├── backend/
│   ├── main.py              # FastAPI entry point
│   ├── image_processor.py   # Image tiling logic
│   ├── coordinate_transformer.py  # Coordinate conversion
│   ├── heatmap_generator.py # Gaussian heatmap generation
│   └── requirements.txt     # Python dependencies
├── package.json
├── tsconfig.json
└── next.config.js           # API proxy config
```

## Code Style Guidelines

### TypeScript/React

#### Imports
```typescript
// Order: React/Next → Third-party → Local
"use client";

import React, { useState, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Upload, Eye } from 'lucide-react';
import imageCompression from 'browser-image-compression';
import UploadMinimal from './components/UploadMinimal';
```

#### Components
- Use function components with `export default function ComponentName()`
- Props interface above component: `interface ComponentNameProps { ... }`
- Inline components (Card, Badge) defined within file if small
- "use client" directive for client components

#### Types
```typescript
// Use interfaces for object shapes
interface SaliencyPoint {
  x: number;
  y: number;
  score: number;
  label?: string;
  drop_off_risk?: 'High' | 'Medium' | 'Low';
}

// Use type for unions/intersections
type ViewMode = 'original' | 'heatmap';
```

#### Naming Conventions
- **Components**: PascalCase (`UploadMinimal.tsx`)
- **Files**: PascalCase for components, camelCase for utilities
- **Variables/Functions**: camelCase (`handleFileChange`, `isAnalyzing`)
- **Constants**: camelCase (no SCREAMING_CASE)
- **Types/Interfaces**: PascalCase (`APIResponse`, `AnalysisResult`)

#### Tailwind CSS
- Use `clsx` + `tailwind-merge` via `cn()` helper
- Prefer utility classes over custom CSS
- Korean UI text embedded directly (not i18n)

```typescript
function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
```

### Python/FastAPI

#### Style
- Type hints on all function parameters and returns
- Docstrings for complex functions (triple-quoted)
- Korean comments where context helps

```python
async def analyze_tile(
    client,
    tile,
    tile_index: int,
    total_tiles: int,
    total_image_width: int,
    total_image_height: int
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """단일 타일을 분석합니다."""
```

#### Imports
```python
# Order: stdlib → third-party → local
import os
import io
import json
from typing import Tuple, List, Dict, Any

from fastapi import FastAPI, UploadFile, File, HTTPException
from PIL import Image
import numpy as np

from image_processor import split_image_into_tiles
```

#### Error Handling
- Use `try/except` with specific exception types
- Return empty results on failure, don't crash entire request
- Log with `print(..., flush=True)` for container compatibility

## Coordinate System

**Critical**: All coordinates use normalized 0-1000 range.

```
x: 0 = left edge, 1000 = right edge
y: 0 = top edge, 1000 = bottom edge
box_2d format: [ymin, xmin, ymax, xmax]
```

Frontend converts to actual pixels: `px = (normalized / 1000) * imageWidth`

## API Contract

### POST /analyze (backend:8080)

Request: `multipart/form-data` with `file` field (image)

Response:
```json
{
  "heatmap_image": "data:image/png;base64,...",
  "saliency_points": [
    {
      "x": 500,
      "y": 150,
      "score": 0.9,
      "label": "상품명",
      "drop_off_risk": "Low",
      "drop_off_reason": ""
    }
  ],
  "analysis": {
    "title": "상품명",
    "score": 85,
    "issues": ["..."],
    "suggestions": ["..."]
  },
  "image_width": 750,
  "image_height": 5000
}
```

## Environment Variables

```bash
GEMINI_API_KEY=...              # Required: Google Gemini API key
NEXT_PUBLIC_API_URL=/api        # Optional: Backend API URL (default: /api proxy)
PORT=8080                       # Optional: Backend port (default: 8080)
```

## Common Patterns

### Async Image Processing
Backend uses tiling for long images (max 2500px/tile, 200px overlap).
Tiles processed in parallel with `asyncio.gather()`.

### Error Recovery
```python
results = await asyncio.gather(*tasks, return_exceptions=True)
for result in results:
    if isinstance(result, Exception):
        # Log and continue, don't fail entire request
```

### Korean UI Text
All user-facing text is in Korean. Examples:
- "이미지를 업로드하세요" (Upload an image)
- "분석 시작하기" (Start analysis)
- "이탈 위험" (Drop-off risk)

## Anti-Patterns to Avoid

1. **Don't use `any` types** - Define proper interfaces
2. **Don't skip error handling** - Backend may timeout on large images
3. **Don't hardcode URLs** - Use environment variables
4. **Don't ignore the coordinate system** - Always normalize to 0-1000
5. **Don't block on single tile failure** - Process other tiles

## Dependencies of Note

### Frontend
- `browser-image-compression`: Client-side image compression before upload
- `framer-motion`: All animations
- `lucide-react`: Icons

### Backend
- `google-genai`: Gemini Vision API (not google-ai-generativelanguage)
- `opencv-python-headless`: No GUI dependencies
- `scipy`: For scientific computations in heatmap generation
