"""화면과 발주 검토가 쓰는 모델을 바꾼다. 활성 모델은 항상 하나다."""

from sqlalchemy import Connection, Engine, text

from app.api.errors import ApiError


def lock_active_model(conn: Connection) -> None:
    """트랜잭션이 끝날 때까지 활성 모델이 바뀌지 않게 한다. 평가를 등록할 때도 이 잠금을 쓴다."""
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('activate_model'))"))


def activate(engine: Engine, run_id: int) -> None:
    with engine.begin() as conn:  # 예외가 나면 모두 되돌려 기존 모델이 유지된다
        lock_active_model(conn)
        if conn.scalar(text("SELECT EXISTS (SELECT 1 FROM eval_runs WHERE status IN ('QUEUED', 'RUNNING'))")):
            raise ApiError(409, "EVALUATION_ACTIVE", "평가가 끝날 때까지 모델을 바꿀 수 없습니다.")
        conn.execute(text("UPDATE model_runs SET is_active = false WHERE is_active"))
        changed = conn.execute(text("UPDATE model_runs SET is_active = true "
                                    "WHERE run_id = :id AND status = 'SUCCEEDED' AND is_eligible"), {"id": run_id})
        if changed.rowcount != 1:
            raise ApiError(409, "MODEL_NOT_ELIGIBLE", "채택 조건을 만족하는 모델이 아닙니다.")
