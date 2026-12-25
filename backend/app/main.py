import asyncio
import logging
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, Response
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings, get_settings
from app.db import app_engine

logger = logging.getLogger(__name__)

LLM_PROBE_TIMEOUT_S = 0.5

app = FastAPI(title="DemandLens AI")


def probe_db(engine: Engine) -> str:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return "ok"
    except SQLAlchemyError as error:
        logger.warning("DB 연결 실패: %s", type(error).__name__)
        return "down"


async def probe_llm(client: httpx.AsyncClient, base_url: str) -> str:
    try:
        response = await client.get(f"{base_url}/health")
    except (httpx.HTTPError, httpx.InvalidURL):
        return "down"
    # 모델을 불러오는 중이면 503이 온다. 아직 쓸 수 없으므로 down이다.
    return "ok" if response.status_code == 200 else "down"


@app.get("/api/health")
async def health(
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
    engine: Annotated[Engine, Depends(app_engine)],
) -> dict[str, str]:
    """LLM이 꺼져 있어도 대시보드는 쓸 수 있으므로, DB가 끊겼을 때만 503이다."""
    async with httpx.AsyncClient(timeout=LLM_PROBE_TIMEOUT_S) as client:
        db, router, coder = await asyncio.gather(
            asyncio.to_thread(probe_db, engine),
            probe_llm(client, settings.local_llm_router_url),
            probe_llm(client, settings.local_llm_coder_url),
        )
    if db != "ok":
        response.status_code = 503
    return {
        "status": "ok" if db == "ok" else "unavailable",
        "db": db,
        "router": router,
        "coder": coder,
        "gemini": "configured" if settings.gemini_api_key.get_secret_value() else "not_configured",
    }
