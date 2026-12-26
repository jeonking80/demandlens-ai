FROM python:3.12-slim

# LightGBM 실행에 필요하다.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --create-home app
WORKDIR /srv

# 코드만 바뀌면 의존성을 다시 설치하지 않도록 먼저 설치한다.
COPY pyproject.toml .
RUN mkdir app && touch app/__init__.py && pip install --no-cache-dir -e ".[dev]"

COPY . .
# 볼륨을 붙여도 실행 계정이 쓸 수 있도록 폴더를 미리 만든다.
RUN mkdir models && chown app models
USER app

# DB 구조를 먼저 맞춘다. 워커 루프가 프로세스 안에서 돌므로 uvicorn은 반드시 1개만 띄운다.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1"]
