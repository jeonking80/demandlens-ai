# DemandLens AI

공개 판매 데이터로 만든 자연어 판매 조회, 다음 주 판매량 예측, 발주 검토 서비스다. 개발 중이며 전체 계획은 [개발계획서.md](개발계획서.md)에 있다.

## 실행

Docker Desktop과 Python 3.11 이상이 필요하다.

1. `.env.example`을 `.env`로 복사하고 `change-me`로 시작하는 값을 모두 바꾼다. 로그인 계정도 여기서 정한다.
2. 원본 데이터를 받는다: `python scripts/fetch_data.py`
3. 실행한다: `docker compose up -d --build --wait`
4. `http://127.0.0.1:3100`에 접속한다.

Windows에서 빌드가 `failed to execute bake`로, 화면 시험이 `Vitest failed to find the current suite`로 실패하면 현재 폴더의 드라이브 문자가 소문자(`e:\`)인 것이다. 대문자 경로(`cd E:\...`)로 이동한 뒤 다시 실행한다.

## 테스트

```bash
docker compose run --rm backend pytest -q              # 임시 DB를 만들어 쓰므로 적재한 데이터에 영향이 없다
docker compose run --rm backend pytest -m real_data    # 원본 파일로 합계 대조와 모델 학습, 약 1분
npm --prefix frontend run test -- --run
```

백엔드 API를 바꾸면 `python scripts/generate_api_types.py`로 화면의 API 타입(`frontend/lib/api-types.ts`)을 다시 만든다. 손으로 고치지 않는다.

## 데이터 교체

원본 파일은 하나만 적재할 수 있다. 다른 파일로 바꾸려면 DB를 초기화한다. **적재한 데이터, 학습 결과, 평가 기록이 모두 지워진다.**

```bash
docker compose down -v
docker compose up -d --build --wait
```

그다음 새 파일을 적재한다. `.env`의 `DEMANDLENS_RO_PASSWORD`를 바꿨을 때도 같은 방법으로 초기화해야 적용된다.

## 데이터 출처

Chen, D. (2015). *Online Retail* [Dataset]. UCI Machine Learning Repository. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), [DOI](https://doi.org/10.24432/C5BW33). 재고와 입고 수량은 원본에 없어 가상으로 만든 값을 쓴다.
