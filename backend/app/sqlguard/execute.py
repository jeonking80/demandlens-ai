"""검사를 통과한 SQL을 읽기 전용 계정으로 실행한다."""

import logging
import time
from dataclasses import dataclass
from typing import Any

import psycopg
from sqlalchemy import Connection, Engine

from app.sqlguard.ast_check import CheckedSql

logger = logging.getLogger(__name__)

MAX_ROWS = 500
TIMEOUT_MS = 5_000


class SqlFailed(Exception):
    """DB 오류 문구에는 데이터 값이 들어갈 수 있어 SQLSTATE만 밖으로 전한다."""

    def __init__(self, sqlstate: str | None):
        super().__init__(f"SQL_FAILED {sqlstate}")
        self.sqlstate = sqlstate


@dataclass(frozen=True)
class QueryResult:
    columns: list[str]
    rows: list[tuple[Any, ...]]
    truncated: bool  # 500행이 넘어 잘렸는지
    forecast_run_id: int | None  # 예측 뷰를 읽었을 때 그 예측을 만든 모델
    sql_ms: int


def _active_run(conn: Connection) -> int | None:
    return conn.exec_driver_sql("SELECT run_id FROM analytics.forecast_next_week LIMIT 1").scalar()


def run_readonly(engine: Engine, checked: CheckedSql, timeout_ms: int = TIMEOUT_MS) -> QueryResult:
    """`engine`은 읽기 전용 계정(`ro_engine`)이다. 제한시간은 `TIMEOUT_MS`보다 줄일 수만 있다."""
    with engine.connect().execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True) as conn:
        conn.exec_driver_sql(f"SET LOCAL statement_timeout = {max(1, min(timeout_ms, TIMEOUT_MS))}")
        # 한 트랜잭션에서는 같은 시점의 데이터만 보이므로, 이 뒤에 모델이 바뀌어도 번호와 예측이 어긋나지 않는다.
        run_id = _active_run(conn) if "forecast_next_week" in checked.views else None
        started = time.perf_counter()
        try:
            # LIMIT으로 감싸면 정렬 순서가 보장되지 않으므로 서버 커서로 필요한 만큼만 읽는다.
            with conn.connection.cursor(name="analysis") as cursor:
                cursor.execute(checked.sql)
                rows = cursor.fetchmany(MAX_ROWS + 1)
                columns = [column.name for column in cursor.description]
        except psycopg.Error as error:
            logger.warning("분석 SQL 실행 실패: %s", error)
            raise SqlFailed(error.sqlstate) from error
        sql_ms = round((time.perf_counter() - started) * 1000)
    return QueryResult(columns, rows[:MAX_ROWS], len(rows) > MAX_ROWS, run_id, sql_ms)
