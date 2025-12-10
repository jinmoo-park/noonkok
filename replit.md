# 눈콕 (NunKok) - AI 시선 분석 서비스

## 개요
상세페이지 이미지를 업로드하면 AI가 디자인 요소(텍스트, 이미지, 도형 등)를 분석하여:
- 주요 디자인 요소의 좌표를 표시
- 고객의 시선 흐름을 예측
- 어느 단계에서 이탈될 것 같은지 예측

## 기술 스택

### 프론트엔드
- **Framework**: Next.js 15 (App Router)
- **UI**: Tailwind CSS v4, Framer Motion
- **언어**: TypeScript
- **이미지 처리**: browser-image-compression (클라이언트 측 압축)

### 백엔드 (경량화 버전)
- **Framework**: FastAPI (Python)
- **AI**: Google Gemini API (Vision + 분석)
- **이미지 처리**: Pillow, NumPy
- **용량**: ~50MB (PyTorch/EasyOCR 제거)

## 프로젝트 구조
```
/
├── app/                        # Next.js 프론트엔드
│   ├── page.tsx               # 메인 페이지 (업로드 + 분석 결과)
│   ├── layout.tsx             # 레이아웃
│   ├── globals.css            # 전역 스타일 (Tailwind)
│   └── components/            # 컴포넌트
│       └── UploadMinimal.tsx
├── backend/
│   ├── main_lite.py           # 경량화된 FastAPI (현재 사용)
│   ├── requirements_lite.txt  # 경량 의존성
│   ├── main.py                # 원본 (PyTorch/EasyOCR 필요)
│   └── requirements.txt       # 원본 의존성
├── package.json
├── next.config.js             # API 프록시 설정 포함
└── tsconfig.json
```

## 환경 변수
- `GEMINI_API_KEY`: Google Gemini API 키 (필수)
- `NEXT_PUBLIC_API_URL`: 백엔드 API URL (기본값: /api → 프록시)

## 워크플로우
- **Frontend**: `npm run dev` (포트 5000)
- **Backend**: `cd backend && python main_lite.py` (포트 8080)

## 좌표 시스템
- **정규화 좌표**: 0-1000 범위 (이미지 크기와 무관)
- x: 0 = 왼쪽, 1000 = 오른쪽
- y: 0 = 위쪽, 1000 = 아래쪽
- 프론트엔드에서 실제 이미지 크기에 맞게 변환

## 주요 기능
1. 이미지 업로드 및 자동 압축 (긴 상세페이지 지원)
2. AI 기반 디자인 요소 인식 (Gemini Vision)
3. 시선 흐름 분석 및 히트맵 생성 (Pillow)
4. 이탈 위험 지점 예측 (High/Medium/Low)

## 분석 알고리즘

### 집중도 점수 (score)
- 랭크 기반 정규화로 상대적 중요도 표현
- 상위 10%: 0.80-0.95, 상위 40%: 0.50-0.79, 상위 70%: 0.20-0.49, 나머지: 0.05-0.19

### 이탈 위험도 분포
- High: 최대 20% (심각한 UX 문제)
- Medium: 최대 35% (개선 필요)
- Low: 나머지 (양호)

### 시선 패턴 인식
- F패턴, Z패턴, 지그재그 등 자연스러운 시선 흐름 분석
- x좌표 다양성을 통한 실제 사용자 시선 경로 시뮬레이션

## 최근 변경사항
- 2025-12-10: 시선 분석 품질 개선 (집중도 평가 엄격화, 시선 패턴 인식)
- 2025-12-10: 히트맵 시각화 개선 (집중 영역 하이라이트, 비집중 영역 어둡게)
- 2025-12-10: 좌표 일치 문제 해결 (패널과 마커 동기화)
- 2025-12-10: 백엔드 경량화 (PyTorch/EasyOCR → Gemini Vision + Pillow)
- 2025-12-10: 좌표 시스템 정규화 (0-1000 범위)
- 2025-12-10: Next.js API 프록시 설정 추가
