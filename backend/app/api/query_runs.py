from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import Engine, text

from app.auth import require_admin
from app.db import app_engine

router = APIRouter(prefix="/api/admin/query-runs", tags=["query-runs"], dependencies=[Depends(require_admin)])


class QueryRun(BaseModel):
    query_id: int
    created_at: datetime
    role: Literal["staff", "admin"]
    question: str
    model: str
    outcome_code: str
    sql_verdict: str | None  # SQL 안전성 검사의 판정. 통과했으면 ALLOWED
    generated_sql: str | None
    sql_execution_count: int


@router.get("")
def list_query_runs(engine: Annotated[Engine, Depends(app_engine)], blocked: bool = False) -> list[QueryRun]:
    """최근 50건. `blocked`면 안전성 검사가 막은 질의만 준다."""
    where = "WHERE outcome_code = 'SQL_BLOCKED'" if blocked else ""
    with engine.connect() as conn:
        rows = conn.execute(text(f"""
            SELECT query_id, created_at, role, question, model, outcome_code, sql_verdict, generated_sql,
                   sql_execution_count
            FROM query_runs {where} ORDER BY query_id DESC LIMIT 50""")).mappings()
        return [QueryRun(**row) for row in rows]
