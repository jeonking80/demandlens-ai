from sqlalchemy import text

URL = "/api/admin/query-runs"

INSERT = text("""
    INSERT INTO query_runs (role, question, provider, model, prompt_version, anchor_date, outcome_code, sql_verdict,
                            generated_sql, sql_execution_count)
    VALUES ('staff', :question, 'local', 'm', 'v', '2011-12-04', :outcome, :verdict, :sql, 0)""")


def add(engine, *rows):
    with engine.begin() as conn:
        for question, outcome, verdict in rows:
            conn.execute(INSERT, {"question": question, "outcome": outcome, "verdict": verdict, "sql": "SELECT 1"})


def test_blocked_log_has_only_what_the_guard_stopped(login, db_engine):
    add(db_engine, ("정상", "OK", "ALLOWED"), ("삭제", "SQL_BLOCKED", "STATEMENT"),
        ("오타", "SQL_FAILED", "SYNTAX_ERROR"), ("기간", "NEEDS_CLARIFICATION", None),
        ("다른 테이블", "SQL_BLOCKED", "TABLE"))
    admin = login("admin")
    blocked = admin.get(URL, params={"blocked": True}).json()
    assert [row["question"] for row in blocked] == ["다른 테이블", "삭제"]  # 최근 것부터
    assert blocked[1] | {"query_id": 0, "created_at": ""} == {
        "query_id": 0, "created_at": "", "role": "staff", "question": "삭제", "model": "m",
        "outcome_code": "SQL_BLOCKED", "sql_verdict": "STATEMENT", "generated_sql": "SELECT 1",
        "sql_execution_count": 0}
    assert len(admin.get(URL).json()) == 5


def test_only_the_latest_50(login, db_engine):
    add(db_engine, *[(f"질문 {number}", "SQL_BLOCKED", "TABLE") for number in range(51)])
    found = login("admin").get(URL, params={"blocked": True}).json()
    assert (len(found), found[0]["question"], found[-1]["question"]) == (50, "질문 50", "질문 1")


def test_official_evaluation_stays_in_the_list(login, db_engine):
    with db_engine.begin() as conn:
        experiment = conn.scalar(text("INSERT INTO training_experiments DEFAULT VALUES RETURNING experiment_id"))
        run_id = conn.scalar(text("INSERT INTO model_runs (experiment_id, algorithm) VALUES (:id, 'xgboost') "
                                  "RETURNING run_id"), {"id": experiment})
        add_run = text("INSERT INTO eval_runs (status, case_set, llm_config, config_hash, cases_sha256, "
                       "forecast_run_id, matches_manifest, is_official) "
                       "VALUES ('SUCCEEDED', 'final', 'gemini', '', '', :run_id, :official, :official)")
        conn.execute(add_run, {"run_id": run_id, "official": True})
        conn.execute(add_run, [{"run_id": run_id, "official": False}] * 51)
    ids = [row["job_id"] for row in login("admin").get("/api/admin/evaluations").json()]
    assert ids == [*range(52, 2, -1), 1]
