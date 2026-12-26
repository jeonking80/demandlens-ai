import threading
import time
from contextlib import contextmanager

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.etl.job import import_job
from app.jobs.registry import JobSpec
from app.jobs.worker import Worker, claim_next, recover_interrupted
from tests.etl.factory import write_xlsx

ITEMS = [("1", "22384", 10, "2010-12-06 09:00", 1.65), ("2", "22384", 4, "2010-12-19 12:00", 1.65)]


def noop(conn):
    pass


@pytest.fixture
def engine(test_db_urls, clean_db):
    engine = create_engine(test_db_urls["app"], poolclass=NullPool)
    yield engine
    engine.dispose()


def spec(handler, on_status=None):
    return JobSpec("import_runs", "job_id", handler, on_status)


def enqueue(engine, name="a.xlsx", status="QUEUED"):
    sql = "INSERT INTO import_runs (file_name, status) VALUES (:n, CAST(:s AS job_status)) RETURNING job_id"
    with engine.begin() as conn:
        return conn.scalar(text(sql), {"n": name, "s": status})


def state(engine, job_id):
    with engine.connect() as conn:
        sql = "SELECT status::text, error FROM import_runs WHERE job_id = :id"
        return tuple(conn.execute(text(sql), {"id": job_id}).one())


def wait_for(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.02)
    raise AssertionError("제한시간 안에 조건이 만족되지 않음")


def finished(engine, job_id):
    return lambda: state(engine, job_id)[0] in ("SUCCEEDED", "FAILED")


@contextmanager
def running(engine, *specs):
    worker = Worker(engine, specs, poll_s=0.02, retry_s=0.05)
    thread = threading.Thread(target=worker.run_blocking, daemon=True)
    thread.start()
    try:
        yield worker
    finally:
        worker.stop()
        thread.join(10)
        assert not thread.is_alive()


def kill_worker_connection(engine):
    with engine.begin() as conn:
        killed = conn.scalars(text("""
            SELECT pg_terminate_backend(l.pid) FROM pg_locks l JOIN pg_database d ON d.oid = l.database
            WHERE l.locktype = 'advisory' AND l.granted AND d.datname = current_database()""")).all()
    assert killed == [True]


def test_result_and_success_are_saved_together(engine):
    seen = []

    def finalize(conn):
        conn.execute(text("INSERT INTO products (sku, name) VALUES ('1', 'A')"))
        time.sleep(0.3)
        with engine.connect() as other:  # 커밋 전에는 다른 연결에서 보이지 않는다
            seen.append(other.scalar(text("SELECT count(*) FROM products")))

    job = enqueue(engine)
    with running(engine, spec(lambda job_id: finalize)):
        wait_for(finished(engine, job))
    assert state(engine, job) == ("SUCCEEDED", None)
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM products")) == 1
        sql = "SELECT extract(epoch FROM finished_at - started_at) FROM import_runs"
        assert conn.scalar(text(sql)) >= 0.3  # 저장에 걸린 시간도 들어간다
    assert seen == [0]


def test_failures_are_recorded_and_the_loop_continues(engine):
    def fail_while_saving(conn):
        conn.execute(text("INSERT INTO products (sku, name) VALUES ('1', 'A')"))
        raise ValueError("저장 실패")

    def handler(job_id):
        name = names[job_id]
        if name == "body":
            raise ValueError("계산 실패")
        return fail_while_saving if name == "save" else noop

    names = {}
    with running(engine, spec(handler)):
        for name, expected in (("body", ("FAILED", "ValueError: 계산 실패")),
                               ("save", ("FAILED", "ValueError: 저장 실패")),
                               ("ok", ("SUCCEEDED", None))):
            with engine.begin() as conn:  # 번호를 먼저 알려 준 뒤 등록이 보이게 한다
                sql = "INSERT INTO import_runs (file_name) VALUES ('a.xlsx') RETURNING job_id"
                job = conn.scalar(text(sql))
                names[job] = name
            wait_for(finished(engine, job))
            assert state(engine, job) == expected
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM products")) == 0


def test_only_one_connection_can_claim_a_job(engine):
    job = enqueue(engine)
    results, barrier = [], threading.Barrier(2)

    def claim():
        with engine.connect() as conn:
            barrier.wait()
            results.append(claim_next(conn, spec(noop)))

    threads = [threading.Thread(target=claim) for _ in range(2)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(results, key=str) == [job, None]


def test_restart_fails_running_jobs_and_keeps_queued_ones(engine):
    # 같은 종류는 1건만 대기·실행할 수 있어 서로 다른 종류로 만든다.
    interrupted = enqueue(engine, status="RUNNING")
    with engine.begin() as conn:
        queued = conn.scalar(text("INSERT INTO training_experiments DEFAULT VALUES RETURNING experiment_id"))
    training = JobSpec("training_experiments", "experiment_id", lambda job_id: noop, None)
    with running(engine, spec(lambda job_id: noop), training):
        wait_for(finished(engine, interrupted))
        sql = "SELECT status::text FROM training_experiments WHERE experiment_id = :id"

        def trained():
            with engine.connect() as conn:
                return conn.scalar(text(sql), {"id": queued}) == "SUCCEEDED"

        wait_for(trained)
        assert state(engine, interrupted) == ("FAILED", "INTERRUPTED")
        again = enqueue(engine)
        wait_for(finished(engine, again))
        assert state(engine, again) == ("SUCCEEDED", None)


def test_a_stopped_worker_releases_the_lock_even_with_a_pooled_engine(db_engine, engine):
    for _ in range(2):
        job = enqueue(engine)
        with running(db_engine, spec(lambda job_id: noop)):
            wait_for(finished(engine, job))


def test_children_change_in_the_same_transaction(engine):
    def on_status(conn, job_id, status, error):
        sql = "UPDATE model_runs SET status = CAST(:s AS job_status), error = :e WHERE experiment_id = :id"
        conn.execute(text(sql), {"s": status, "e": error, "id": job_id})

    def children():
        with engine.connect() as conn:
            return [tuple(row) for row in conn.execute(text("SELECT status::text, error FROM model_runs"))]

    training = JobSpec("training_experiments", "experiment_id", lambda job_id: noop, on_status)
    with engine.connect() as conn:
        with conn.begin():
            conn.execute(text("""WITH e AS (INSERT INTO training_experiments DEFAULT VALUES RETURNING experiment_id)
                INSERT INTO model_runs (experiment_id, algorithm)
                SELECT experiment_id, a FROM e, unnest(ARRAY['lightgbm','xgboost']) a"""))
        claim_next(conn, training)
        assert children() == [("RUNNING", None)] * 2
        assert recover_interrupted(conn, [training]) == 1
        assert children() == [("FAILED", "INTERRUPTED")] * 2


def test_a_second_backend_does_not_touch_running_jobs(engine):
    release, started = threading.Event(), threading.Event()

    def handler(job_id):
        started.set()
        release.wait(10)
        return noop

    job = enqueue(engine)
    with running(engine, spec(handler)):
        assert started.wait(5)
        with running(engine, spec(handler)):
            time.sleep(0.3)
            assert state(engine, job) == ("RUNNING", None)
        release.set()
        wait_for(finished(engine, job))
    assert state(engine, job) == ("SUCCEEDED", None)


def test_worker_recovers_after_losing_its_connection(engine):
    started, release, saved = threading.Event(), threading.Event(), []

    def handler(job_id):
        started.set()
        release.wait(10)
        return lambda conn: saved.append(job_id)

    job = enqueue(engine)
    with running(engine, spec(handler)):
        assert started.wait(5)
        kill_worker_connection(engine)
        release.set()
        wait_for(finished(engine, job))
        assert state(engine, job) == ("FAILED", "INTERRUPTED")
        again = enqueue(engine)
        wait_for(finished(engine, again))
        assert state(engine, again) == ("SUCCEEDED", None)


def test_worker_recovers_when_the_connection_drops_while_idle(engine):
    with running(engine, spec(lambda job_id: noop)):
        def locked():
            with engine.connect() as conn:
                return conn.scalar(text("SELECT count(*) FROM pg_locks l JOIN pg_database d ON d.oid = l.database "
                                        "WHERE locktype = 'advisory' AND datname = current_database()"))
        wait_for(locked)
        kill_worker_connection(engine)
        job = enqueue(engine)
        wait_for(finished(engine, job))
        assert state(engine, job) == ("SUCCEEDED", None)


def test_import_interrupted_before_commit_leaves_nothing(engine, tmp_path):
    write_xlsx(tmp_path / "a.xlsx", *ITEMS)
    real = import_job(engine, tmp_path)
    interrupt = [True]

    def handler(job_id):
        finalize = real.handler(job_id)

        def save_then_lose_connection(conn):
            finalize(conn)
            assert conn.scalar(text("SELECT count(*) FROM sales_lines")) == 2
            if interrupt.pop():
                kill_worker_connection(engine)

        return save_then_lose_connection

    def counts():
        with engine.connect() as conn:
            sql = "SELECT (SELECT count(*) FROM sales_lines), (SELECT count(*) FROM weekly_sales)"
            return tuple(conn.execute(text(sql)).one())

    first = enqueue(engine)
    with running(engine, spec(handler)):
        wait_for(finished(engine, first))
        assert state(engine, first) == ("FAILED", "INTERRUPTED")
        assert counts() == (0, 0)
        interrupt.append(False)
        second = enqueue(engine)
        wait_for(finished(engine, second))
        assert state(engine, second) == ("SUCCEEDED", None)
    assert counts()[0] == 2


def test_database_errors_do_not_leak_values(engine):
    def finalize(conn):
        conn.execute(text("INSERT INTO products (sku, name) VALUES ('1', :name), ('1', :name)"), {"name": "SECRET MUG"})

    job = enqueue(engine)
    with running(engine, spec(lambda job_id: finalize)):
        wait_for(finished(engine, job))
    status, error = state(engine, job)
    assert status == "FAILED"
    assert "23505" in error and "SECRET" not in error
