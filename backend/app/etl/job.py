"""적재 작업."""

from pathlib import Path

from sqlalchemy import Connection, Engine, text

from app.etl.load import ImportRejected, parse_file, store_sales
from app.etl.weekly import rebuild_weekly
from app.jobs.registry import Finalize, JobSpec
from app.replenishment import rebuild_inventory


def import_job(engine: Engine, data_dir: Path) -> JobSpec:
    def handler(job_id: int) -> Finalize:
        with engine.connect() as conn:
            name = conn.scalar(text("SELECT file_name FROM import_runs WHERE job_id = :id"), {"id": job_id})
        path = data_dir / name
        if not path.is_file():
            raise ImportRejected("FILE_NOT_FOUND")
        parsed = parse_file(path)

        def finalize(conn: Connection) -> None:
            store_sales(conn, parsed, job_id)
            rebuild_weekly(conn)
            rebuild_inventory(conn)

        return finalize

    return JobSpec("import_runs", "job_id", handler)
