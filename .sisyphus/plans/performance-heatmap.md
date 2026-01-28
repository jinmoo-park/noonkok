# noonkok 성능 및 히트맵 가시성 개선

## TL;DR

> **Quick Summary**: 병렬 처리 코드에서 꼬인 재시도 로직 복구 + 히트맵을 파란색 단일 톤으로 변경하여 가시성 대폭 개선
> 
> **Deliverables**:
> - 재시도 로직 복구 (max_retries=3, 원래 백오프 계산식)
> - 파란색 히트맵 오버레이 (집중 영역 투명, 비집중 영역 진한 파란색)
> 
> **Estimated Effort**: Medium (4-6시간)
> **Parallel Execution**: YES - 2 waves
> **Critical Path**: Task 1 (진단) → Task 2 (속도 해결) → Task 4 (통합 테스트)

---

## Context

### Original Request
사용자가 보고한 두 가지 문제:
1. **속도 문제**: "타일 X/Y 완료" 로그 중간에 멈춤. 과거에는 병렬로 1분 30초에 완료됐으나, WCAG 로직 추가→롤백 후 매번 실패
2. **히트맵 가시성**: 검정색 오버레이가 눈에 안 띔. 푸른색 단일 톤으로 변경 요청

### Interview Summary
**Key Discussions**:
- 로그 멈춤 위치: "타일 X/Y 완료" 중간 (일부 타일만 완료)
- 타임아웃 스킵 불가: 모든 청크가 분석되어야 의미 있음
- 히트맵: 빨간색은 이탈위험에 사용 중 → 파란색 계열 요청
- **사용자 요청**: 타임아웃보다 "논리적 해결" 우선

**Research Findings**:
- 커밋된 버전: 순차 처리 (`max_workers=1`, `MIN_REQUEST_INTERVAL=1.0`)
- 작업 디렉토리: 병렬 처리 (`max_workers=20`, `MIN_REQUEST_INTERVAL=0.1`)
- API 타임아웃 없음 (무한 대기 가능)
- 모델: `gemini-3-flash-preview` (프리뷰 모델 - 불안정할 수 있음)

### Metis Review
**Identified Gaps** (addressed):
- "논리적 해결" 요청: 타임아웃 없이 무한 대기 → 재시도 로직 복구로 해결
- 히트맵 색상 코드 미확정 → 진한 파란색 (#0000AA) + 알파 그라데이션

### ROOT CAUSE DISCOVERY (Critical)
**현재 코드 vs 1분 30초 완료 시점 차이 발견!**

| 설정 | 정상 작동 시점 (추정) | 현재 작업 디렉토리 |
|------|----------------------|-------------------|
| max_retries | 3 | **5** |
| 백오프 계산 | `delay * (2 ** attempt) * 2.5` | `5 * (2 ** attempt)` |
| 최대 대기 | ~48초 | **~155초** |

**문제**: max_retries=5 + 지수 백오프 = 단일 타일이 **최대 2분 35초** 재시도
→ 병렬 처리에서 모든 타일이 동시에 503 받으면 전체가 멈춘 것처럼 보임

---

## Work Objectives

### Core Objective
병렬 처리 코드에서 꼬인 재시도 로직 복구 + 히트맵 가시성 대폭 개선

### Concrete Deliverables
1. `backend/main.py`: 재시도 로직 복구 (max_retries=3, 원래 백오프)
2. `backend/main.py`: 파란색 히트맵 생성 로직
3. `app/page.tsx`: 필요시 프론트엔드 오버레이 투명도 조정

### Definition of Done
- [ ] 5+ 타일 이미지 분석 시 2분 내 완료 (1분 30초 목표)
- [ ] 모든 타일이 정상 완료됨 (부분 결과 아님)
- [ ] 히트맵이 육안으로 명확히 구분됨 (파란색 오버레이)

### Must Have
- 재시도 로직 복구: max_retries=3, 원래 백오프 계산식
- 병렬 처리 구조 유지 (asyncio.gather + ThreadPoolExecutor)
- 파란색 단일 톤 히트맵 (집중 영역 투명)

### Must NOT Have (Guardrails)
- 타임아웃 추가하지 않음 (사용자 요청)
- 모델 변경 금지 (gemini-3-flash-preview 유지)
- 프론트엔드 레이아웃/기능 변경 금지
- heatmap_generator.py 수정 금지 (사용되지 않음, main.py에서 직접 생성)

---

## Verification Strategy (MANDATORY)

### Test Decision
- **Infrastructure exists**: NO
- **User wants tests**: Manual-only
- **Framework**: none

### Manual QA Procedures

**테스트 이미지 준비:**
- 긴 이미지 (5000px+ 높이) → 4-5개 타일 생성
- 일반 이미지 (2000px 높이) → 1-2개 타일 생성

**검증 방법:**
1. 터미널 로그 확인: 모든 타일 완료 (타임아웃 없이)
2. 브라우저에서 결과 확인: 히트맵 색상, 분석 결과
3. 응답 시간 측정: 1분 30초 ~ 2분 이내

---

## Execution Strategy

### Parallel Execution Waves

```
Wave 1 (Start Immediately):
├── Task 1: 재시도 로직 복구 (독립적)
└── Task 2: 히트맵 색상 변경 (독립적)

Wave 2 (After Wave 1):
└── Task 3: 통합 테스트 및 검증

Critical Path: Task 1 → Task 3
Parallel Speedup: Task 1, 2가 독립적으로 병렬 실행 가능
```

### Dependency Matrix

| Task | Depends On | Blocks | Can Parallelize With |
|------|------------|--------|---------------------|
| 1 | None | 3 | 2 |
| 2 | None | 3 | 1 |
| 3 | 1, 2 | None | None (final) |

### Agent Dispatch Summary

| Wave | Tasks | Recommended Agents |
|------|-------|-------------------|
| 1 | 1, 2 | quick category, 병렬 실행 |
| 2 | 3 | quick category, 수동 검증 |

---

## TODOs

- [x] 1. 재시도 로직 복구: 꼬인 설정을 원래대로 복원

  **What to do**:
  - `call_gemini_with_retry` 함수의 재시도 로직 복구:
    1. `max_retries`: 5 → **3**으로 복원
    2. 백오프 계산식 복원: `5 * (2 ** attempt)` → `delay * (2 ** attempt) * 2.5`
  - 이로써 최대 재시도 대기 시간: ~155초 → ~48초로 단축
  - 병렬 처리 구조는 유지 (asyncio.gather + ThreadPoolExecutor)

  **구현 방향**:
  ```python
  # backend/main.py:75 수정
  async def call_gemini_with_retry(client, model, contents, config, max_retries=3, initial_delay=2, request_id: str = "default"):
  
  # backend/main.py:137 수정
  wait_time = delay * (2 ** attempt) * 2.5  # 5초, 12.5초, 31.25초 (원래 계산식)
  ```

  **Must NOT do**:
  - 타임아웃 추가 (사용자 요청 - 무한 대기 허용)
  - 병렬 처리 구조 변경
  - 모델 변경

  **Recommended Agent Profile**:
  - **Category**: `quick`
    - Reason: 단순 값 복원, 2줄 수정
  - **Skills**: []
    - 특별한 스킬 필요 없음

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Task 2)
  - **Blocks**: Task 3
  - **Blocked By**: None

  **References**:

  **Pattern References**:
  - `backend/main.py:75` - call_gemini_with_retry 함수 시그니처 (max_retries 수정)
  - `backend/main.py:137` - 백오프 계산식 (wait_time 수정)

  **커밋된 버전 참조** (원래 값 확인):
  - `git show HEAD:backend/main.py | grep -A 5 "max_retries"` 실행 결과 참조

  **WHY Each Reference Matters**:
  - `max_retries`: 5 → 3으로 줄이면 최대 재시도 횟수 감소
  - `wait_time`: 원래 계산식으로 복원하면 대기 시간 패턴 복구

  **Acceptance Criteria**:

  **Manual Execution Verification:**
  - [ ] 코드 확인:
    - `backend/main.py:75`에서 `max_retries=3` 확인
    - `backend/main.py:137`에서 `delay * (2 ** attempt) * 2.5` 확인
  - [ ] 테스트:
    - 긴 이미지 업로드 (5000px+ 높이)
    - 터미널 로그에서 모든 타일 완료 확인
    - 예상 시간: 1분 30초 ~ 2분

  **Evidence Required:**
  - [ ] 터미널 로그 (모든 타일 완료)
  - [ ] 응답 시간 기록

  **Commit**: YES
  - Message: `fix(backend): restore retry logic to original settings (max_retries=3, original backoff)`
  - Files: `backend/main.py`
  - Pre-commit: 수동 테스트 통과

---

- [x] 2. 히트맵 색상 변경: 검정색 → 파란색 단일 톤

  **What to do**:
  - `backend/main.py:743-762` 히트맵 RGBA 생성 로직 수정
  - 색상 변경:
    - 현재: RGB(0, 0, 0) 검정색
    - 변경: RGB(0, 50, 170) 진한 파란색 (navy blue 계열)
  - 알파 채널:
    - 집중도 높음 (score 높음) → 투명 (알파 0)
    - 집중도 낮음 (score 낮음) → 불투명 (알파 200+)
  - 프론트엔드 opacity 조정 (필요시)

  **구현 방향**:
  ```python
  # backend/main.py:745-762 수정
  # 파란색 RGBA 이미지 생성
  heatmap_rgba = np.zeros((height, width, 4), dtype=np.uint8)
  heatmap_rgba[:, :, 0] = 0      # R = 0
  heatmap_rgba[:, :, 1] = 50     # G = 50 (약간의 녹색으로 시안 느낌)
  heatmap_rgba[:, :, 2] = 170    # B = 170 (진한 파란색)
  
  # 알파: 집중도 높으면 투명, 낮으면 불투명
  inverted = 255 - heatmap_uint8
  alpha_normalized = (inverted.astype(np.float32) / 255.0)
  alpha_normalized = np.power(alpha_normalized, 0.4)  # 더 강한 대비
  alpha = (alpha_normalized * 220).astype(np.uint8)   # 최대 알파 220
  heatmap_rgba[:, :, 3] = alpha
  ```

  **Must NOT do**:
  - heatmap_generator.py 수정 (사용되지 않음)
  - 컬러맵(JET, HOT) 사용 금지 (단일 톤 요청)
  - 프론트엔드 히트맵 표시 로직 변경

  **Recommended Agent Profile**:
  - **Category**: `quick`
    - Reason: 단순 색상 값 변경
  - **Skills**: []
    - 특별한 스킬 필요 없음

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Task 1)
  - **Blocks**: Task 3
  - **Blocked By**: None

  **References**:

  **Pattern References**:
  - `backend/main.py:743-762` - 현재 히트맵 RGBA 생성 (수정 대상)
  - `backend/main.py:756-761` - 알파 채널 계산 (수정 대상)
  - `app/page.tsx:590` - 프론트엔드 히트맵 오버레이 opacity (확인 필요)

  **WHY Each Reference Matters**:
  - `heatmap_rgba[:, :, 0-2]`: RGB 색상 값 변경 위치
  - `alpha_normalized`: 투명도 계산 로직 (감마 보정 조정)
  - 프론트엔드 opacity: 백엔드 변경 후 추가 조정 필요 여부 판단

  **Acceptance Criteria**:

  **Manual Execution Verification:**
  - [ ] Using playwright browser automation:
    - Navigate to: `http://localhost:5000`
    - Action: 테스트 이미지 업로드 → 분석 완료 대기
    - Verify: 히트맵 오버레이가 파란색으로 표시됨
    - Verify: 집중 영역은 투명하게 원본 이미지 보임
    - Verify: 비집중 영역은 진한 파란색으로 표시
    - Screenshot: `.sisyphus/evidence/task-3-heatmap.png`

  **Evidence Required:**
  - [ ] 변경 전/후 스크린샷 비교
  - [ ] 파란색 히트맵이 육안으로 명확히 구분됨

  **Commit**: YES
  - Message: `style(backend): change heatmap from black to blue for better visibility`
  - Files: `backend/main.py`
  - Pre-commit: 수동 시각 확인

---

- [x] 3. 통합 테스트 및 검증

  **What to do**:
  - 전체 흐름 테스트:
    1. 긴 이미지 업로드 (5000px+)
    2. 터미널 로그 확인 (모든 타일 완료)
    3. 브라우저에서 결과 확인 (파란색 히트맵 + 분석 결과)
    4. 응답 시간 측정 (1분 30초 ~ 2분 이내)
  - 엣지 케이스 테스트:
    1. 작은 이미지 (타일 1개)
    2. 매우 긴 이미지 (타일 10개+)
    3. 분석 결과 0개 (히트맵 포인트 없음)

  **Must NOT do**:
  - 추가 기능 구현
  - 코드 수정 (테스트만)

  **Recommended Agent Profile**:
  - **Category**: `quick`
    - Reason: 수동 테스트 + 결과 기록
  - **Skills**: [`playwright`, `dev-browser`]
    - `playwright`: 브라우저 자동화 테스트
    - `dev-browser`: 스크린샷 캡처

  **Parallelization**:
  - **Can Run In Parallel**: NO
  - **Parallel Group**: Sequential (final)
  - **Blocks**: None
  - **Blocked By**: Task 1, Task 2

  **References**:

  **Test References**:
  - Task 1, 2의 수정된 코드

  **WHY Each Reference Matters**:
  - 모든 변경사항이 통합되어 정상 동작하는지 확인

  **Acceptance Criteria**:

  **Manual Execution Verification:**
  - [ ] 백엔드 시작:
    - Command: `cd backend && python main.py`
    - Expected: 서버 시작 로그
  - [ ] 프론트엔드 시작:
    - Command: `npm run dev`
    - Expected: 서버 시작, http://localhost:5000 접근 가능
  - [ ] Using playwright browser automation:
    - Navigate to: `http://localhost:5000`
    - Action: 긴 이미지 업로드 (5000px+ 높이)
    - Verify: 2분 내 분석 완료 (모든 타일 정상 처리)
    - Verify: 파란색 히트맵 표시
    - Verify: saliency_points 표시 (점/선/숫자)
    - Screenshot: `.sisyphus/evidence/task-3-final.png`

  **Evidence Required:**
  - [ ] 전체 흐름 스크린샷
  - [ ] 터미널 로그 (타일별 처리 시간)
  - [ ] 응답 시간 기록 (목표: 1분 30초)

  **Commit**: NO (테스트만)

---

## Commit Strategy

| After Task | Message | Files | Verification |
|------------|---------|-------|--------------|
| 1 | `fix(backend): restore retry logic to original settings` | backend/main.py | 수동 테스트 |
| 2 | `style(backend): change heatmap from black to blue` | backend/main.py | 시각 확인 |

---

## Success Criteria

### Verification Commands
```bash
cd backend && python main.py  # 백엔드 시작
npm run dev                   # 프론트엔드 시작
# 브라우저에서 http://localhost:5000 접근
# 긴 이미지 업로드 후 결과 확인
```

### Final Checklist
- [ ] 5+ 타일 이미지 분석 시 1분 30초 ~ 2분 내 완료
- [ ] 모든 타일이 정상 완료됨 (부분 결과 아님)
- [ ] 히트맵이 파란색으로 명확히 표시됨
- [ ] 기존 기능 (포인트, 라벨, 분석 결과) 정상 동작
