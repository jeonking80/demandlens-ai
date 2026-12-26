import asyncio
from collections.abc import Awaitable
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StringConstraints
from sqlalchemy import Engine

from app.analysis.service import AnalysisResponse, analyze
from app.api.errors import ApiError
from app.auth import User, require_user
from app.config import Settings, get_settings
from app.db import app_engine, ro_engine
from app.llm.options import llm_options
from app.llm.probe import PROBE_TIMEOUT_S, probe_llm

router = APIRouter(prefix="/api", tags=["analysis"], dependencies=[Depends(require_user)])

DISCONNECT_POLL_S = 0.2
STATUS = {"LLM_BUSY": 503, "LLM_UNAVAILABLE": 503, "LLM_TIMEOUT": 504}  # 나머지 분석 오류는 422


class Query(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    option: str  # GET /api/llm/options의 name


class ErrorDetail(BaseModel):
    code: str
    message: str


class AnalysisError(BaseModel):
    """답하지 못한 경우에도 생성된 SQL과 처리시간을 볼 수 있게 함께 보낸다."""

    error: ErrorDetail
    analysis: AnalysisResponse


class Option(BaseModel):
    name: str
    model: str
    is_external: bool
    status: Literal["ok", "down", "configured"]  # 외부 모델은 접속해 보지 않고 키가 있다는 것만 알린다
    timeout_s: float


@router.get("/llm/options")
async def get_llm_options(settings: Annotated[Settings, Depends(get_settings)]) -> list[Option]:
    options = llm_options(settings).values()

    async def status(option) -> str:
        return "configured" if option.is_external else await probe_llm(client, option.base_url.removesuffix("/v1"))

    async with httpx.AsyncClient(timeout=PROBE_TIMEOUT_S) as client:
        found = await asyncio.gather(*map(status, options))
    return [Option(name=option.name, model=option.model, is_external=option.is_external, status=state,
                   timeout_s=option.timeout_s) for option, state in zip(options, found, strict=True)]


@router.post("/analysis/query", response_model=AnalysisResponse,
             responses={422: {"model": AnalysisError}, 503: {"model": AnalysisError}, 504: {"model": AnalysisError}})
async def query(body: Query, request: Request, user: Annotated[User, Depends(require_user)],
                settings: Annotated[Settings, Depends(get_settings)], engine: Annotated[Engine, Depends(app_engine)],
                readonly: Annotated[Engine, Depends(ro_engine)]):
    option = llm_options(settings).get(body.option)
    if option is None:
        raise ApiError(422, "INVALID_REQUEST", "선택할 수 없는 모델입니다.")
    response = await _unless_disconnected(request, analyze(
        body.question, option, user, engine=engine, readonly=readonly, deadline_s=settings.analysis_deadline_s))
    if response.code == "OK":
        return response
    error = AnalysisError(error=ErrorDetail(code=response.code, message=response.message), analysis=response)
    return JSONResponse(error.model_dump(mode="json"), status_code=STATUS.get(response.code, 422))


async def _unless_disconnected[T](request: Request, work: Awaitable[T]) -> T:
    """화면에서 취소하면 접속이 끊긴다. 서버가 알아서 멈추지는 않으므로 직접 확인해 추론을 취소한다."""
    task = asyncio.ensure_future(work)
    try:
        while not (await asyncio.wait({task}, timeout=DISCONNECT_POLL_S))[0]:
            if await request.is_disconnected():
                raise ApiError(499, "CANCELLED", "요청이 취소됐습니다.")  # 받을 사람은 이미 없다
        return task.result()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)  # 추론 순서를 내놓고 연결을 닫을 때까지 기다린다
