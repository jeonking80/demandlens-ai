import threading

import pytest
from sqlalchemy import text

URL = "/api/admin/model-runs"


@pytest.fixture
def models(db_engine, clean_db):
    """후보 2개는 채택할 수 있고, 나머지 2개는 할 수 없는 완료된 실험."""
    with db_engine.begin() as conn:
        sql = "INSERT INTO training_experiments (status) VALUES ('SUCCEEDED') RETURNING experiment_id"
        experiment = conn.scalar(text(sql))
        return {algorithm: conn.scalar(text(
            "INSERT INTO model_runs (experiment_id, algorithm, status, selection_role, is_eligible, anchor_date) "
            "VALUES (:e, :a, 'SUCCEEDED', :role, :ok, '2011-12-04') RETURNING run_id"),
            {"e": experiment, "a": algorithm, "role": role, "ok": role is not None})
            for algorithm, role in (("naive_last_week", None), ("moving_avg_4w", "baseline_candidate"),
                                    ("lightgbm", "ml_candidate"), ("xgboost", None))}


def active(engine):
    with engine.connect() as conn:
        return conn.scalars(text("SELECT run_id FROM model_runs WHERE is_active")).all()


def code(response):
    return response.status_code, response.json().get("error", {}).get("code")


def test_switching_models(login, db_engine, models):
    admin = login("admin")
    for name in ("lightgbm", "moving_avg_4w", "moving_avg_4w"):
        response = admin.post(f"{URL}/{models[name]}/activate")
        assert (response.status_code, response.json()) == (200, {"run_id": models[name]})
        assert active(db_engine) == [models[name]]


def test_ineligible_model_keeps_the_current_one(login, db_engine, models):
    admin = login("admin")
    admin.post(f"{URL}/{models['moving_avg_4w']}/activate")
    with db_engine.begin() as conn:  # 자격이 있어도 완료되지 않은 모델은 채택할 수 없다
        conn.execute(text("UPDATE model_runs SET status = 'FAILED' WHERE algorithm = 'lightgbm'"))
    for run_id in (models["xgboost"], models["lightgbm"], 999):
        assert code(admin.post(f"{URL}/{run_id}/activate")) == (409, "MODEL_NOT_ELIGIBLE")
        assert active(db_engine) == [models["moving_avg_4w"]]


@pytest.mark.parametrize("status", ["QUEUED", "RUNNING"])
def test_model_is_fixed_while_an_evaluation_is_active(login, db_engine, models, status):
    admin = login("admin")
    admin.post(f"{URL}/{models['moving_avg_4w']}/activate")
    with db_engine.begin() as conn:
        conn.execute(text("INSERT INTO eval_runs (status, case_set, llm_config, config_hash, cases_sha256) "
                          "VALUES (CAST(:s AS job_status), 'dev', 'gemini', 'h', 'c')"), {"s": status})
    assert code(admin.post(f"{URL}/{models['lightgbm']}/activate")) == (409, "EVALUATION_ACTIVE")
    assert active(db_engine) == [models["moving_avg_4w"]]
    with db_engine.begin() as conn:
        conn.execute(text("UPDATE eval_runs SET status = 'FAILED'"))
    assert admin.post(f"{URL}/{models['lightgbm']}/activate").status_code == 200


def test_there_is_always_exactly_one_active_model(login, db_engine, models):
    sessions = [login("admin") for _ in range(4)]
    assert sessions[0].post(f"{URL}/{models['lightgbm']}/activate").status_code == 200
    done, counts, statuses = threading.Event(), [], []

    def watch():
        while not done.is_set():
            counts.append(len(active(db_engine)))

    def switch(session, name):
        for _ in range(15):
            statuses.append(session.post(f"{URL}/{models[name]}/activate").status_code)

    watcher = threading.Thread(target=watch)
    switchers = [threading.Thread(target=switch, args=(session, name))
                 for session, name in zip(sessions, ["lightgbm", "moving_avg_4w"] * 2, strict=True)]
    watcher.start()
    [thread.start() for thread in switchers]
    [thread.join() for thread in switchers]
    done.set()
    watcher.join()
    assert statuses == [200] * 60
    assert len(counts) > 20
    assert set(counts) == {1}
