# API

확인일 2026-12-26. 화면 주소(`http://127.0.0.1:3100`)로 부른다. 요청과 응답의 정확한 형식은 백엔드의 `http://127.0.0.1:8000/docs`와 [api-types.ts](../frontend/lib/api-types.ts)에 있다.

## 공통

- 로그인하면 `demandlens_session` 쿠키를 받는다. 12시간 동안 쓸 수 있다.
- 권한: 로그인하지 않으면 401 `UNAUTHENTICATED`, 담당자가 관리자 API를 부르면 403 `FORBIDDEN`
- 오류는 모두 `{"error": {"code": "...", "message": "..."}}` 형식이다.
- 입력이 잘못되면 422 `INVALID_REQUEST`다. 메시지에는 항목 이름만 있고 입력값은 없다.
- 처리하지 못한 오류는 500 `INTERNAL_ERROR`다. DB가 끊겼을 때도 이 코드가 나온다.

## 누구나

| 요청 | 하는 일 |
|---|---|
| `POST /api/auth/login` | `{"username", "password"}`. 틀리면 401 `INVALID_CREDENTIALS` |
| `POST /api/auth/logout` | 쿠키를 지운다. 204 |
| `GET /api/health` | DB와 LLM 상태. DB가 끊겼을 때만 503 |

## 담당자와 관리자

| 요청 | 하는 일 | 오류 |
|---|---|---|
| `GET /api/auth/me` | 로그인한 계정 | |
| `GET /api/dashboard?start_week&end_week` | 기간 합계, 주별 추이, 상위 10개, 지난주 대비 증감. 날짜는 월요일이고 생략하면 전체 기간 | 404 `NO_SALES_DATA` |
| `GET /api/products` | 분석 대상 50개 품목. 적재 전에는 빈 목록 | |
| `GET /api/products/{sku}` | 판매 이력, 예측, 모델 비교, 가상 재고. 채택한 모델이 없으면 `model`이 `null` | 404 `PRODUCT_NOT_FOUND` |
| `POST /api/replenishment/preview` | 발주 검토량을 계산하고 기록한다. 실제 발주는 하지 않는다 | 404 `PRODUCT_NOT_FOUND`, 409 `NO_ACTIVE_MODEL` |
| `GET /api/llm/options` | 고를 수 있는 LLM과 상태(`ok`, `down`, `configured`) | |
| `POST /api/analysis/query` | 질문을 SQL로 바꿔 조회한다 | 아래 표 |

발주 검토 요청은 `{"sku", "available_units", "inbound_units", "safety_stock"}`이다. 예측값을 함께 보내면 거절한다. 예측은 서버가 활성 모델에서만 읽는다.

```
발주 검토량 = max(0, 올림(예측 판매량 + 안전재고 - 현재 재고 - 입고 예정))
```

### 자연어 분석

요청은 `{"question": "최근 4주 판매량 상위 10개 품목", "option": "local_coder"}`이고 질문은 500자까지다. 오류일 때도 `error` 옆의 `analysis`에 생성된 SQL, 기간, 처리시간을 함께 보낸다. 적재한 데이터가 없으면 `analysis` 없이 404 `NO_SALES_DATA`다.

| 코드 | HTTP | 뜻 |
|---|---:|---|
| `OK` | 200 | 조회함. 답의 뜻이 맞는다는 보장은 아니다 |
| `NEEDS_CLARIFICATION` | 422 | 기간이나 기준이 모호해 되물음 |
| `UNSUPPORTED` | 422 | 가진 데이터로 답할 수 없거나 허용하지 않는 요청 |
| `PERIOD_OUT_OF_RANGE` | 422 | 데이터에 없는 기간 |
| `PERIOD_MISMATCH` | 422 | SQL이 읽는 기간이 질문과 다름 |
| `PERIOD_UNVERIFIABLE` | 422 | SQL이 읽는 기간을 확인할 수 없음 |
| `SQL_BLOCKED` | 422 | 허용하지 않는 SQL |
| `SQL_FAILED` | 422 | SQL 실행 실패 또는 LLM의 응답 형식 오류 |
| `LLM_BUSY` | 503 | 다른 질문을 처리하느라 30초 넘게 기다림 |
| `LLM_UNAVAILABLE` | 503 | LLM 서버를 쓸 수 없음 |
| `LLM_TIMEOUT` | 504 | 제한시간 초과 |

## 관리자

작업 등록은 202와 작업 번호를 돌려주고 바로 끝난다. 진행 상태(`QUEUED`, `RUNNING`, `SUCCEEDED`, `FAILED`)는 조회로 확인한다. 같은 종류의 작업이 대기 중이거나 실행 중이면 409 `JOB_ALREADY_ACTIVE`, 없는 번호를 조회하면 404 `JOB_NOT_FOUND`다.

| 요청 | 하는 일 | 오류 |
|---|---|---|
| `POST /api/admin/imports` | `{"file_name": "online_retail.xlsx"}`. `data/raw` 폴더의 파일을 적재한다 | 404 `FILE_NOT_FOUND` |
| `GET /api/admin/imports`, `/{job_id}` | 적재 결과와 제외 사유별 행 수 | |
| `POST /api/admin/model-runs` | 모델 4개를 학습하고 비교한다 | |
| `GET /api/admin/model-runs`, `/{experiment_id}` | **실험** 번호로 조회한다 | |
| `POST /api/admin/model-runs/{run_id}/activate` | **모델 실행** 번호로 채택한다 | 409 `MODEL_NOT_ELIGIBLE`, `EVALUATION_ACTIVE` |
| `POST /api/admin/evaluations` | `{"case_set": "dev", "llm_config": "qwen14b_gpu"}` | 409 `NO_ACTIVE_MODEL`, `EVAL_MANIFEST_MISMATCH` |
| `GET /api/admin/evaluations`, `/{job_id}` | 요약과 문항별 결과 | |
| `GET /api/admin/query-runs?blocked=true` | 질의 기록. `blocked=true`면 막힌 SQL만 | |

목록은 최근 50건이다. 평가 목록에는 오래된 공식 결과도 항상 들어 있다.
