# 백엔드 디버깅 및 테스트 가이드

## 문제: 콘솔 메시지가 안 나타남

코드는 main.py에 제대로 들어가 있습니다 (확인 완료).
문제는 서버가 새 코드를 로드하지 않았을 가능성이 높습니다.

## 해결 방법

### 1. 서버 완전히 재시작

```bash
# 현재 실행 중인 uvicorn 프로세스 종료 (Ctrl+C)
# 그 다음 다시 시작
python -m uvicorn main:app --reload --host 0.0.0.0 --port 8080
```

### 2. 포트 충돌 확인

다른 서버가 8080 포트를 사용 중일 수 있습니다:

```bash
# 포트 사용 확인 (Windows)
netstat -ano | findstr :8080

# 프로세스 종료 (PID 확인 후)
taskkill /PID <PID> /F
```

### 3. 다른 포트로 시도

```bash
python -m uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

### 4. 코드 검증

```bash
# 구문 오류 확인
python -m py_compile main.py

# 함수 존재 확인
python -c "import main; print(hasattr(main, 'chunk_image_with_overlap'))"
```

## 예상 콘솔 출력

서버가 제대로 시작되면:
```
INFO:     Uvicorn running on http://0.0.0.0:8080
INFO:     Started reloader process
INFO:     Started server process
INFO:     Application startup complete.
```

이미지 업로드 시:
```
이미지 전처리 중...
이미지 분할 중...
이미지 분할 중... (5개 조각)
조각 1/5 분석 중...
조각 2/5 분석 중...
...
텍스트 좌표 추출 중...
PaddleOCR found 45 text boxes
좌표 교정 중...
히트맵 생성 중...
분석 완료
```

## 테스트 방법

### 간단한 테스트 (브라우저)

1. 서버 시작 후 브라우저에서 접속:
   ```
   http://localhost:8080/docs
   ```

2. Swagger UI에서 `/analyze` 엔드포인트 테스트
   - "Try it out" 클릭
   - 이미지 파일 업로드
   - "Execute" 클릭
   - 서버 콘솔 확인

### Python 스크립트 테스트

```python
import requests

url = "http://localhost:8080/analyze"
files = {"file": open("test_image.png", "rb")}

print("Uploading image...")
response = requests.post(url, files=files)

if response.status_code == 200:
    result = response.json()
    print(f"Success! Found {len(result['saliency_points'])} points")
else:
    print(f"Error: {response.status_code}")
    print(response.text)
```

## 다음 단계: 프론트엔드 수정

백엔드가 제대로 작동하면, 프론트엔드에 진행 상황 표시를 추가해야 합니다.
