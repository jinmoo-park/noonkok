# 눈콕 (NunKok) - AI 시선 분석 서비스

## 개요
상세페이지 이미지를 업로드하면 AI가 디자인 요소(텍스트, 이미지, 도형 등)를 분석하여:
- 주요 디자인 요소의 좌표를 표시
- 고객의 시선 흐름을 예측
- 어느 단계에서 이탈될 것 같은지 예측

## 기술 스택

### 프론트엔드 (Replit)
- **Framework**: Next.js 15 (App Router)
- **UI**: Tailwind CSS v4, Framer Motion
- **언어**: TypeScript
- **이미지 처리**: browser-image-compression (클라이언트 측 압축)

### 백엔드 (외부 서버)
- **Framework**: FastAPI (Python)
- **AI**: Google Gemini API
- **OCR**: EasyOCR (한국어 + 영어)
- **이미지 처리**: OpenCV, Pillow
- 참고: PyTorch 등 대용량 패키지로 인해 Replit에서 직접 실행 불가

## 프로젝트 구조
```
/
├── app/                     # Next.js 프론트엔드
│   ├── page.tsx            # 메인 페이지 (업로드 + 분석 결과)
│   ├── layout.tsx          # 레이아웃
│   ├── globals.css         # 전역 스타일 (Tailwind)
│   └── components/         # 컴포넌트
│       └── UploadMinimal.tsx
├── backend/                 # Python 백엔드 (외부 배포용)
│   ├── main.py             # FastAPI 메인
│   ├── requirements.txt    # Python 의존성
│   └── Dockerfile          # 도커 배포용
├── package.json
├── next.config.js
└── tsconfig.json
```

## 환경 변수
- `NEXT_PUBLIC_API_URL`: 백엔드 API 서버 URL (기본값: http://localhost:8080)
- 백엔드에서 필요:
  - `GEMINI_API_KEY`: Google Gemini API 키

## 실행 방법

### 프론트엔드 (Replit)
```bash
npm run dev  # 포트 5000에서 실행
```

### 백엔드 (외부 서버)
```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8080
```

## 주요 기능
1. 이미지 업로드 및 자동 압축 (긴 상세페이지 지원)
2. AI 기반 디자인 요소 인식 (Gemini Vision)
3. OCR 텍스트 추출 (EasyOCR)
4. 시선 흐름 분석 및 히트맵 생성
5. 이탈 위험 지점 예측 (High/Medium/Low)

## 최근 변경사항
- 2025-12-10: 프로젝트 초기 설정 완료 (package.json, tsconfig.json 등)
