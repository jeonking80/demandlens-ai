"""DB에 등록된 작업을 하나씩 실행하는 워커.

전용 연결로 잠금을 잡은 워커만 작업 상태를 바꾼다. 연결이 끊기면 DB가 잠금을 풀기 때문에,
끊긴 뒤에는 결과를 버리고 다시 연결해 남은 작업을 정리한다.
"""

import asyncio
import logging
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from app.jobs.registry import JobSpec

logger = logging.getLogger(__name__)

LOCK = "hashtext('demandlens_worker')"
MAX_RETRY_S = 30.0


class ConnectionLost(Exception):
    pass


@contextmanager
def _transaction(conn: Connection) -> Iterator[None]:
    # SQLAlchemy는 끊긴 연결을 새 연결로 조용히 바꾼다. 새 연결에는 잠금이 없으므로 쓰면 안 된다.
    if conn.invalidated:
        raise ConnectionLost("워커 전용 연결이 끊김")
    with conn.begin():
        yield


def claim_next(conn: Connection, spec: JobSpec) -> int | None:
    with _transaction(conn):
        job_id = conn.scalar(text(f"""
            UPDATE {spec.table} SET status = 'RUNNING', started_at = now()
            WHERE {spec.id_col} = (
              SELECT {spec.id_col} FROM {spec.table} WHERE status = 'QUEUED'
              ORDER BY {spec.id_col} FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING {spec.id_col}"""))
        if job_id is not None and spec.on_status:
            spec.on_status(conn, job_id, "RUNNING", None)
    return job_id


def recover_interrupted(conn: Connection, specs: Sequence[JobSpec]) -> int:
    """이전 워커가 끝내지 못한 작업을 실패로 바꾼다. 잠금을 잡은 뒤에만 부른다."""
    recovered = 0
    for spec in specs:
        with _transaction(conn):
            running = conn.scalars(text(f"SELECT {spec.id_col} FROM {spec.table} WHERE status = 'RUNNING'")).all()
            for job_id in running:
                _finish(conn, spec, job_id, "FAILED", "INTERRUPTED")
        recovered += len(running)
    return recovered


def _finish(conn: Connection, spec: JobSpec, job_id: int, status: str, error: str | None) -> None:
    # now()는 트랜잭션을 시작한 시각이라 저장에 걸린 시간이 빠진다.
    changed = conn.execute(
        text(f"""UPDATE {spec.table}
                 SET status = CAST(:status AS job_status), error = :error, finished_at = clock_timestamp()
                 WHERE {spec.id_col} = :id AND status = 'RUNNING'"""),
        {"status": status, "error": error, "id": job_id},
    ).rowcount
    if changed != 1:
        raise RuntimeError(f"{spec.table} {job_id}번은 실행 중인 작업이 아님")
    if spec.on_status:
        spec.on_status(conn, job_id, status, error)


def describe(error: Exception) -> str:
    """작업 기록에 남길 오류. DB 오류 문구에는 데이터 값이 들어갈 수 있어 종류와 코드만 남긴다."""
    if isinstance(error, DBAPIError):
        return f"DB 오류 {getattr(error.orig, 'sqlstate', None) or type(error).__name__}"
    if hasattr(error, "code"):  # ImportRejected처럼 코드가 있는 오류
        return str(error)[:500]
    return f"{type(error).__name__}: {error}"[:500]


class Worker:
    def __init__(self, engine: Engine, specs: Sequence[JobSpec], poll_s: float = 1.0, retry_s: float = 1.0):
        self._engine = engine
        self._specs = specs
        self._poll_s = poll_s
        self._retry_s = retry_s
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        """작업이 CPU를 오래 써도 API가 응답하도록 별도 스레드에서 돈다."""
        await asyncio.to_thread(self.run_blocking)

    def run_blocking(self) -> None:
        delay = self._retry_s
        while not self._stop.is_set():
            try:
                with self._engine.connect() as conn:
                    # 연결 풀에 돌려주면 잠금이 남아 다음 워커가 시작하지 못한다. 떼어 내면 닫을 때 풀린다.
                    conn.detach()
                    if self._wait_for_lock(conn):
                        recovered = recover_interrupted(conn, self._specs)
                        logger.info("워커 시작, 중단된 작업 %d건 정리", recovered)
                        delay = self._retry_s
                        self._work(conn)
            except Exception as error:
                # 어떤 오류든 워커가 멈추면 이후 작업이 모두 대기 상태로 남는다.
                logger.warning("워커 연결을 다시 맺음(%s), %.0f초 뒤 재시도", describe(error), delay)
                self._stop.wait(delay)
                delay = min(delay * 2, MAX_RETRY_S)

    def _wait_for_lock(self, conn: Connection) -> bool:
        while not self._stop.is_set():
            with _transaction(conn):
                if conn.scalar(text(f"SELECT pg_try_advisory_lock({LOCK})")):
                    return True
            self._stop.wait(self._poll_s)
        return False

    def _work(self, conn: Connection) -> None:
        while not self._stop.is_set():
            if not any(self._run_next(conn, spec) for spec in self._specs):
                self._stop.wait(self._poll_s)

    def _run_next(self, conn: Connection, spec: JobSpec) -> bool:
        job_id = claim_next(conn, spec)
        if job_id is None:
            return False
        try:
            finalize = spec.handler(job_id)
            with _transaction(conn):
                finalize(conn)
                _finish(conn, spec, job_id, "SUCCEEDED", None)
        except Exception as error:
            logger.warning("%s %d번 실패: %s", spec.table, job_id, describe(error))
            # 연결이 끊긴 것이면 여기서도 예외가 나고, 다시 연결한 뒤 INTERRUPTED로 정리된다.
            with _transaction(conn):
                _finish(conn, spec, job_id, "FAILED", describe(error))
        return True
