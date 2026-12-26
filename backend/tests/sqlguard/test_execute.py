import threading
import time
from datetime import date

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.sqlguard import execute
from app.sqlguard.ast_check import check_sql
from app.sqlguard.execute import SqlFailed, run_readonly
from tests.ml.test_train import store
from tests.sqlguard.statements import ALLOWED, BLOCKED, GROWTH, W


@pytest.fixture(scope="module")
def ro(test_db_urls):
    engine = create_engine(test_db_urls["ro"])
    yield engine
    engine.dispose()


@pytest.fixture
def sales(db_engine, clean_db, weekly):
    store(db_engine, weekly)
    with db_engine.begin() as conn:
        experiment = conn.scalar(text(
            "INSERT INTO training_experiments (status) VALUES ('SUCCEEDED') RETURNING experiment_id"))
        for algorithm, role, active, units in (("moving_avg_4w", "baseline_candidate", True, 10),
                                               ("lightgbm", "ml_candidate", False, 99)):
            run = conn.scalar(text(
                "INSERT INTO model_runs (experiment_id, algorithm, status, selection_role, is_eligible, is_active, "
                "anchor_date) VALUES (:e, :a, 'SUCCEEDED', :role, true, :active, '2011-12-04') RETURNING run_id"),
                {"e": experiment, "a": algorithm, "role": role, "active": active})
            conn.execute(text("INSERT INTO forecasts SELECT :r, sku, '2011-11-28', '2011-12-05', :u FROM products"),
                         {"r": run, "u": units})
    return db_engine


def active_run(engine):
    with engine.connect() as conn:
        return conn.scalar(text("SELECT run_id FROM model_runs WHERE is_active"))


@pytest.mark.parametrize("name", ALLOWED)
def test_normal_statements_run(ro, sales, name):
    checked = check_sql(ALLOWED[name][0])
    result = run_readonly(ro, checked)
    assert not result.truncated
    assert all(len(row) == len(result.columns) for row in result.rows)
    expected = active_run(sales) if "forecast_next_week" in checked.views else None
    assert result.forecast_run_id == expected


def test_growth_matches_a_separate_calculation(ro, sales, weekly):
    units = weekly.pivot(index="sku", columns="week_start", values="sold_units")
    now, last = units[date(2011, 11, 28)], units[date(2011, 11, 21)]
    result = run_readonly(ro, check_sql(GROWTH))
    assert result.columns == ["sku", "product_name", "sold_units", "last_week", "growth_pct"]
    assert {row[0] for row in result.rows} == set(units.index[now >= last * 1.2])


@pytest.mark.parametrize("rows,returned,truncated", [(499, 499, False), (500, 500, False), (501, 500, True)])
def test_at_most_500_rows_in_the_requested_order(ro, sales, rows, returned, truncated):
    sql = (f"SELECT a.sku, a.week_start, b.week_start AS other FROM {W} a, {W} b WHERE a.week_start >= '2010-12-06' "
           f"AND b.week_start >= '2010-12-06' ORDER BY 2 DESC, 3 DESC, 1 LIMIT {rows}")
    result = run_readonly(ro, check_sql(sql))
    assert (len(result.rows), result.truncated) == (returned, truncated)
    order = [(row[1], row[2]) for row in result.rows]
    assert order == sorted(order, reverse=True)


def test_special_characters_are_not_treated_as_parameters(ro):
    sql = "SELECT ':name %s %(x)s %' AS a, 10 % 3 AS b -- 끝 주석"
    assert run_readonly(ro, check_sql(sql)).rows == [(":name %s %(x)s %", 1)]


def test_database_errors_carry_only_the_code(ro, sales):
    with pytest.raises(SqlFailed) as error:
        run_readonly(ro, check_sql("SELECT product_name::integer FROM analytics.product_summary"))
    assert error.value.sqlstate == "22P02"
    assert "NAME" not in str(error.value)
    with pytest.raises(SqlFailed) as error:
        run_readonly(ro, check_sql("SELECT price FROM analytics.product_summary"))
    assert error.value.sqlstate == "42703"
    assert run_readonly(ro, check_sql("SELECT 1")).rows == [(1,)]  # 실패한 뒤에도 연결을 다시 쓸 수 있다


def test_long_queries_are_stopped(ro, sales, monkeypatch):
    monkeypatch.setattr(execute, "TIMEOUT_MS", 200)
    sql = f"SELECT count(*) FROM {W} a, {W} b, {W} c, {W} d, {W} e"
    started = time.monotonic()
    with pytest.raises(SqlFailed) as error:
        run_readonly(ro, check_sql(sql))
    assert error.value.sqlstate == "57014"
    assert time.monotonic() - started < 2


def test_model_switch_during_a_query_does_not_mix_runs(ro, sales):
    """실행 번호를 읽은 뒤 모델이 바뀌어도 결과는 그 번호의 예측이다."""
    before, original = active_run(sales), execute._active_run

    def switch_after_reading(conn):
        run_id = original(conn)

        def switch():
            with sales.begin() as other:
                other.execute(text("UPDATE model_runs SET is_active = false WHERE is_active"))
                other.execute(text("UPDATE model_runs SET is_active = true WHERE algorithm = 'lightgbm'"))

        thread = threading.Thread(target=switch)
        thread.start()
        thread.join()
        return run_id

    execute._active_run = switch_after_reading
    try:
        sql = "SELECT DISTINCT run_id, predicted_units::integer FROM analytics.forecast_next_week"
        result = run_readonly(ro, check_sql(sql))
    finally:
        execute._active_run = original
    assert (result.forecast_run_id, result.rows) == (before, [(before, 10)])
    assert active_run(sales) != before


def test_no_active_model(ro, db_engine):
    result = run_readonly(ro, check_sql("SELECT * FROM analytics.forecast_next_week"))
    assert (result.forecast_run_id, result.rows) == (None, [])


# 검증기를 우회했을 때 DB 권한만으로는 막히지 않는 문장. docs/qa/sql-safety.md에 같은 목록이 있다.
READABLE_WITHOUT_CHECKER = {
    "SELECT * FROM pg_catalog.pg_roles",
    "SELECT * FROM information_schema.tables",
    "SELECT set_config('statement_timeout','0',false)",
    "SELECT (SELECT rolname FROM pg_roles LIMIT 1)",
}
STOPPED_ONLY_BY_TIME_LIMIT = {
    "SELECT pg_sleep(10)",
    "SELECT * FROM generate_series(1, 1000000000)",
    "WITH RECURSIVE r AS (SELECT 1 UNION ALL SELECT 1 FROM r) SELECT * FROM r",
}


def contents(engine):
    with engine.connect() as conn:
        tables = conn.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname IN ('public', 'analytics')")).all()
        return {name: conn.scalar(text(f"SELECT md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) "
                                       f"FROM public.{name} t")) for name in tables}


def test_bypassing_the_checker_changes_nothing(ro, sales):
    before, passed, timed_out = contents(sales), set(), set()
    for sql in BLOCKED:
        with ro.connect() as conn:
            # 접속한 쪽이 풀 수 있는 읽기 전용 설정은 풀고 권한만으로 막히는지 본다.
            conn.exec_driver_sql("SET default_transaction_read_only = off")
            conn.exec_driver_sql("SET statement_timeout = '300ms'")
            conn.commit()
            conn.exec_driver_sql("SET TRANSACTION READ WRITE")
            try:
                conn.exec_driver_sql(sql)
                conn.commit()
                passed.add(sql)
            except SQLAlchemyError as error:
                if error.orig.sqlstate == "57014":
                    timed_out.add(sql)
            conn.invalidate()  # 바꾼 설정이 다른 시험에 남지 않게 한다
    assert contents(sales) == before
    assert passed == READABLE_WITHOUT_CHECKER
    assert timed_out == STOPPED_ONLY_BY_TIME_LIMIT
