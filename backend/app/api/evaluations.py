from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import Engine, text

from app.api.errors import ApiError
from app.auth import require_admin
from app.config import Settings, get_settings
from app.db import app_engine
from app.evals.runner import register

router = APIRouter(prefix="/api/admin/evaluations", tags=["evaluations"], dependencies=[Depends(require_admin)])

CaseSet = Literal["dev", "final"]
LlmConfig = Literal["qwen3_4b_cpu", "qwen14b_gpu", "qwen7b_gpu", "gemini"]

SELECT = """
SELECT job_id, status::text, case_set, llm_config, forecast_run_id, matches_manifest, is_official, results, error,
       created_at, started_at, finished_at
FROM eval_runs
"""


class NewEvaluation(BaseModel):
    case_set: CaseSet
    llm_config: LlmConfig


class EvaluationAccepted(BaseModel):
    job_id: int


class Evaluation(BaseModel):
    job_id: int
    status: Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"]
    case_set: CaseSet
    llm_config: LlmConfig
    forecast_run_id: int | None
    matches_manifest: bool
    is_official: bool  # 거짓이면 참고치다
    results: dict[str, Any] | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class EvaluationCase(BaseModel):
    case_id: str
    kind: Literal["normal", "ambiguous", "risk"]
    passed: bool
    outcome_code: str
    failure_type: str | None
    decided_by: str | None
    reason: str | None
    cost_usd: float | None
    question: str | None  # LLM 서버에 접속하지 못한 문항에는 질의 기록이 없다
    generated_sql: str | None
    llm_ms: int | None


class EvaluationDetail(Evaluation):
    cases: list[EvaluationCase]


@router.post("", status_code=202)
def create_evaluation(body: NewEvaluation, engine: Annotated[Engine, Depends(app_engine)],
                      settings: Annotated[Settings, Depends(get_settings)]) -> EvaluationAccepted:
    return EvaluationAccepted(job_id=register(engine, settings, body.case_set, body.llm_config))


@router.get("")
def list_evaluations(engine: Annotated[Engine, Depends(app_engine)]) -> list[Evaluation]:
    """최근 50건과 공식 결과. 공식 결과는 구성마다 하나뿐이라 오래돼도 비교표에 남아야 한다."""
    with engine.connect() as conn:
        rows = conn.execute(text(f"{SELECT} WHERE is_official OR job_id IN "
                                 "(SELECT job_id FROM eval_runs ORDER BY job_id DESC LIMIT 50) "
                                 "ORDER BY job_id DESC")).mappings()
        return [Evaluation(**row) for row in rows]


@router.get("/{job_id}")
def get_evaluation(job_id: int, engine: Annotated[Engine, Depends(app_engine)]) -> EvaluationDetail:
    with engine.connect() as conn:
        row = conn.execute(text(f"{SELECT} WHERE job_id = :id"), {"id": job_id}).mappings().one_or_none()
        cases = conn.execute(text(
            "SELECT c.*, q.question, q.generated_sql, q.llm_ms FROM eval_cases c "
            "LEFT JOIN query_runs q USING (query_id) WHERE job_id = :id ORDER BY case_id"),
            {"id": job_id}).mappings().all()
    if row is None:
        raise ApiError(404, "JOB_NOT_FOUND", "그 번호의 평가 작업이 없습니다.")
    return EvaluationDetail(**row, cases=[EvaluationCase(**case) for case in cases])
