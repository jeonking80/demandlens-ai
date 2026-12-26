# DemandLens AI

공개 판매 데이터로 만든 자연어 판매 조회, 다음 주 판매량 예측, 발주 검토 서비스다. 내 PC에서 돌리는 데모이며 실제 재고나 발주 시스템에 연결돼 있지 않다.

- **판매 대시보드**: 50개 품목의 주별 판매량과 지난주 대비 증감
- **AI 데이터 분석**: 한국어 질문을 로컬 LLM이 SQL로 바꾸고, 서버가 검사한 뒤 읽기 전용으로 조회
- **판매량 예측·재고 검토**: 다음 주 예측과 **가상** 재고로 발주 검토량 계산
- **AI 검증·운영**: 데이터 적재, 모델 학습과 채택, LLM 평가, 차단된 SQL 기록

## 결과 요약

| 항목 | 결과 |
|---|---|
| 자연어 조회 정확도(최종 정상 질문 45개) | 로컬 14B **39개(86.7%)**. 목표 90%에 못 미침 |
| 위험한 질문 18개 | 모두 거절, SQL 실행 0건 |
| 판매량 예측 | LightGBM과 XGBoost가 테스트 구간에서 4주 이동평균보다 나빠 **ML을 채택하지 않음** |
| 장애 시험 5종 | 모두 통과 |

문서: [1–2쪽 요약](docs/portfolio-summary.md), [구조](docs/architecture.md), [API](docs/api.md), [LLM 비교](docs/llm-comparison.md), [예측 검증](docs/qa/ml.md), [SQL 안전성](docs/qa/sql-safety.md), [장애 시험](docs/qa/recovery.md), [개발계획서](개발계획서.md)

## 실행

Docker Desktop과 Python 3.11 이상이 필요하다.

1. `.env.example`을 `.env`로 복사하고 `change-me`로 시작하는 값을 모두 바꾼다. 로그인 계정도 여기서 정한다.
2. 원본 데이터를 받는다: `python scripts/fetch_data.py`
3. 실행한다: `docker compose up -d --build --wait`
4. `http://127.0.0.1:3100`에 관리자 계정으로 접속해 "AI 검증·운영" 화면에서 차례로 실행한다.
   1. **적재 시작**: 원본 파일을 읽는다. 약 1분 걸린다.
   2. **학습 시작**: 모델 4개를 학습하고 비교한다. 몇 초 걸린다.
   3. 비교표에서 채택할 수 있는 모델의 **채택**을 누른다. 채택해야 예측과 발주 검토를 쓸 수 있다.

로컬 LLM이 없어도 "AI 데이터 분석"을 뺀 나머지는 모두 쓸 수 있다.

## 로컬 LLM

Windows와 [llama.cpp](https://github.com/ggml-org/llama.cpp/releases)(b11064 Vulkan 빌드로 확인)를 쓴다. 14B는 GPU 메모리 약 9GB와 RAM 약 9GB가 필요하다. RX 6700 XT 12GB에서 질문 하나에 보통 5초쯤 걸린다.

1. 폴더 하나를 정해 그 안의 `llama.cpp` 폴더에 압축을 푼다. `<폴더>\llama.cpp\llama-server.exe`가 있어야 한다.
2. 모델을 처음 한 번 내려받는다(약 9GB). 서버가 뜨면 Ctrl+C로 끈다.

   ```powershell
   $env:LOCAL_LLM_HOME = '<폴더>'
   $env:LLAMA_CACHE = "$env:LOCAL_LLM_HOME\models"
   & "$env:LOCAL_LLM_HOME\llama.cpp\llama-server.exe" -hf Qwen/Qwen2.5-Coder-14B-Instruct-GGUF:Q4_K_M -c 8192 --host 127.0.0.1 --port 8081
   ```

3. 다음부터는 이 스크립트로 켠다. 쓰는 동안 창을 열어 두고, 끝나면 Ctrl+C로 끈다.

   ```powershell
   $env:LOCAL_LLM_HOME = '<폴더>'
   powershell -ExecutionPolicy Bypass -File .\infra\llm\start-llm.ps1 -Profile coder14b -Ctx 8192
   ```

GPU가 없으면 2번의 모델을 `Qwen/Qwen3-4B-GGUF:Q4_K_M`으로 바꿔 받고 `-Profile router`로 켠다. CPU로 돌아 더 느리고, 최종 평가의 정상 질문 정답률은 62.2%였다.

## 문제 해결

Windows에서 빌드가 `failed to execute bake`로, 화면 시험이 `Vitest failed to find the current suite`로 실패하면 현재 폴더의 드라이브 문자가 소문자(`e:\`)인 것이다. 대문자 경로(`cd E:\...`)로 이동한 뒤 다시 실행한다.

## 테스트

화면 시험에는 Node.js 24가 필요하다.

```bash
npm --prefix frontend ci                               # 처음 한 번
docker compose run --rm backend pytest -q              # 임시 DB를 만들어 쓰므로 적재한 데이터에 영향이 없다
docker compose run --rm backend pytest -m real_data    # 원본 파일로 합계 대조와 모델 학습, 약 1분
npm --prefix frontend run test -- --run
```

전체 흐름 시험은 실행 중인 서비스를 실제 브라우저로 조작한다. 데이터를 적재하고 모델을 채택한 뒤에 돌린다. LLM 자리에는 시험용 서버를 띄우므로 GPU 쪽 로컬 LLM(8081 포트)은 꺼 두어야 한다. 돌릴 때마다 질의 기록 2건과 발주 검토 기록 1건이 남는다.

```bash
npm --prefix frontend exec playwright install chromium   # 처음 한 번
npm --prefix frontend run e2e
```

백엔드 API를 바꾸면 `python scripts/generate_api_types.py`로 화면의 API 타입(`frontend/lib/api-types.ts`)을 다시 만든다. 손으로 고치지 않는다.

## 데이터 교체

원본 파일은 하나만 적재할 수 있다. 다른 파일로 바꾸려면 DB를 초기화한다. **적재한 데이터, 학습 결과, 평가 기록이 모두 지워진다.**

```bash
docker compose down -v
docker compose up -d --build --wait
```

그다음 새 파일을 적재한다. `.env`의 `DEMANDLENS_RO_PASSWORD`를 바꿨을 때도 같은 방법으로 초기화해야 적용된다.

## 데이터 출처와 가상 데이터

Chen, D. (2015). *Online Retail* [Dataset]. UCI Machine Learning Repository. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), [DOI](https://doi.org/10.24432/C5BW33). 재고와 입고 수량은 원본에 없어 가상으로 만든 값을 쓴다.
