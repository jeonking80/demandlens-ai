from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import Engine, text

from app.api.errors import ApiError, registering_job
from app.auth import require_admin
from app.db import app_engine
from app.ml.activate import activate
from app.ml.train import new_experiment

router = APIRouter(prefix="/api/admin/model-runs", tags=["model-runs"], dependencies=[Depends(require_admin)])

Status = Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"]

# 한 문장으로 읽어야 실험과 하위 모델의 상태가 어긋나 보이지 않는다.
SELECT = """
SELECT experiment_id, status::text, error, created_at, started_at, finished_at,
       (SELECT json_agg(json_build_object(
                 'run_id', run_id, 'algorithm', algorithm, 'status', m.status, 'error', m.error, 'metrics', metrics,
                 'selection_role', selection_role, 'is_eligible', is_eligible, 'is_active', is_active) ORDER BY run_id)
        FROM model_runs m WHERE m.experiment_id = e.experiment_id) AS runs
FROM training_experiments e
"""


class ExperimentAccepted(BaseModel):
    experiment_id: int
    run_ids: list[int]


class Activated(BaseModel):
    run_id: int


class ModelRun(BaseModel):
    run_id: int
    algorithm: str
    status: Status
    error: str | None
    metrics: dict[str, Any] | None
    selection_role: Literal["ml_candidate", "baseline_candidate"] | None
    is_eligible: bool
    is_active: bool


class Experiment(BaseModel):
    experiment_id: int
    status: Status
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    runs: list[ModelRun]


@router.post("", status_code=202)
def create_experiment(engine: Annotated[Engine, Depends(app_engine)]) -> ExperimentAccepted:
    with registering_job(), engine.begin() as conn:
        experiment_id, run_ids = new_experiment(conn)
    return ExperimentAccepted(experiment_id=experiment_id, run_ids=run_ids)


@router.get("")
def list_experiments(engine: Annotated[Engine, Depends(app_engine)]) -> list[Experiment]:
    """최근 50건."""
    with engine.connect() as conn:
        rows = conn.execute(text(f"{SELECT} ORDER BY experiment_id DESC LIMIT 50")).mappings()
        return [Experiment(**row) for row in rows]


@router.get("/{experiment_id}")
def get_experiment(experiment_id: int, engine: Annotated[Engine, Depends(app_engine)]) -> Experiment:
    with engine.connect() as conn:
        row = conn.execute(text(f"{SELECT} WHERE experiment_id = :id"), {"id": experiment_id}).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "JOB_NOT_FOUND", "그 번호의 학습 작업이 없습니다.")
    return Experiment(**row)


@router.post("/{run_id}/activate")
def activate_model(run_id: int, engine: Annotated[Engine, Depends(app_engine)]) -> Activated:
    """실험 번호가 아니라 모델 실행 번호를 받는다."""
    activate(engine, run_id)
    return Activated(run_id=run_id)
