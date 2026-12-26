"""워커가 실행하는 작업의 종류."""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import Connection, Engine

from app.config import Settings

# 최종 결과를 저장하는 함수. 스스로 커밋하지 않는다. 워커가 완료 기록과 한 트랜잭션에서 실행한다.
Finalize = Callable[[Connection], None]


@dataclass(frozen=True)
class JobSpec:
    table: str
    id_col: str
    handler: Callable[[int], Finalize]
    # 상태 변경과 같은 트랜잭션에서 하위 행을 갱신한다. 인자는 (연결, 작업 ID, 상태, 오류)다.
    on_status: Callable[[Connection, int, str, str | None], None] | None = None


def job_specs(engine: Engine, readonly: Engine, settings: Settings) -> list[JobSpec]:
    # 작업 모듈이 JobSpec을 쓰므로 여기서 불러온다.
    from app.etl.job import import_job
    from app.evals.runner import evaluation_job
    from app.ml.train import training_job

    return [import_job(engine, settings.data_dir), training_job(engine, settings.model_dir),
            evaluation_job(engine, readonly, settings)]
