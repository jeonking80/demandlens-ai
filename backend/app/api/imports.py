from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import Engine, text

from app.api.errors import ApiError, registering_job
from app.auth import require_admin
from app.config import Settings, get_settings
from app.db import app_engine

router = APIRouter(prefix="/api/admin/imports", tags=["imports"], dependencies=[Depends(require_admin)])

COLUMNS = """job_id, status::text, file_name, dataset_hash, source_rows, accepted_rows, rejected_rows,
             rejected_by_reason, error, created_at, started_at, finished_at"""


class ImportRequest(BaseModel):
    # 폴더 구분자와 드라이브 문자를 막아 data/raw 밖의 파일을 가리킬 수 없게 한다.
    file_name: str = Field(pattern=r"^[^/\\:\x00-\x1f]+\.xlsx$", max_length=200)


class ImportAccepted(BaseModel):
    job_id: int


class ImportJob(BaseModel):
    job_id: int
    status: Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"]
    file_name: str
    dataset_hash: str | None
    source_rows: int | None
    accepted_rows: int | None
    rejected_rows: int | None
    rejected_by_reason: dict[str, int] | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


@router.post("", status_code=202)
def create_import(
    body: ImportRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    engine: Annotated[Engine, Depends(app_engine)],
) -> ImportAccepted:
    if not (settings.data_dir / body.file_name).is_file():
        raise ApiError(404, "FILE_NOT_FOUND", "data/raw 폴더에 그 파일이 없습니다.")
    with registering_job(), engine.begin() as conn:
        sql = "INSERT INTO import_runs (file_name) VALUES (:name) RETURNING job_id"
        return ImportAccepted(job_id=conn.scalar(text(sql), {"name": body.file_name}))


@router.get("")
def list_imports(engine: Annotated[Engine, Depends(app_engine)]) -> list[ImportJob]:
    """최근 50건."""
    with engine.connect() as conn:
        rows = conn.execute(text(f"SELECT {COLUMNS} FROM import_runs ORDER BY job_id DESC LIMIT 50")).mappings()
        return [ImportJob(**row) for row in rows]


@router.get("/{job_id}")
def get_import(job_id: int, engine: Annotated[Engine, Depends(app_engine)]) -> ImportJob:
    with engine.connect() as conn:
        sql = f"SELECT {COLUMNS} FROM import_runs WHERE job_id = :id"
        row = conn.execute(text(sql), {"id": job_id}).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "JOB_NOT_FOUND", "그 번호의 적재 작업이 없습니다.")
    return ImportJob(**row)
