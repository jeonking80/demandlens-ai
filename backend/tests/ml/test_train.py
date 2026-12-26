from datetime import date

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import text

from app.jobs.worker import recover_interrupted
from app.ml import boosting
from app.ml.features import build_features
from app.ml.metrics import Metrics, score
from app.ml.train import ALGORITHMS, new_experiment, score_test, training_job
from tests.jobs.test_worker import running, wait_for

pytestmark = pytest.mark.usefixtures("clean_db")


def store(engine, weekly):
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO products (sku, name, active) SELECT s, 'NAME ' || s, true "
                          "FROM unnest(CAST(:s AS text[])) s ON CONFLICT DO NOTHING"), {"s": sorted(set(weekly.sku))})
        conn.execute(text("DELETE FROM weekly_sales"))
        conn.execute(text("INSERT INTO weekly_sales (sku, week_start, sold_units, gross_sales_gbp) "
                          "VALUES (:sku, :week_start, :sold_units, :gross_sales_gbp)"), weekly.to_dict("records"))


def register(engine):
    with engine.begin() as conn:
        return new_experiment(conn)[0]


def rows(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).mappings().all()


def experiment(engine, experiment_id):
    return rows(engine, "SELECT status::text, error FROM training_experiments WHERE experiment_id = :e",
                e=experiment_id)[0]


def runs(engine, experiment_id):
    found = rows(engine, "SELECT *, status::text AS state FROM model_runs WHERE experiment_id = :e", e=experiment_id)
    return {row["algorithm"]: row for row in found}


def run(engine, model_dir):
    experiment_id = register(engine)
    with running(engine, training_job(engine, model_dir)):
        wait_for(lambda: experiment(engine, experiment_id)["status"] in ("SUCCEEDED", "FAILED"), 60)
    return experiment_id


def forecasts(engine, experiment_id):
    return rows(engine, "SELECT algorithm, sku, origin_week, target_week, predicted_units::float AS units "
                        "FROM forecasts JOIN model_runs USING (run_id) WHERE experiment_id = :e "
                        "ORDER BY algorithm, sku, target_week", e=experiment_id)


def test_experiment_saves_everything_and_is_repeatable(db_engine, weekly, tmp_path):
    store(db_engine, weekly)
    first, second = run(db_engine, tmp_path), run(db_engine, tmp_path)
    assert experiment(db_engine, first) == {"status": "SUCCEEDED", "error": None}
    assert forecasts(db_engine, first) == forecasts(db_engine, second)

    found = runs(db_engine, first)
    assert set(found) == set(ALGORITHMS)
    for row in found.values():
        assert (row["state"], row["error"], row["is_active"]) == ("SUCCEEDED", None, False)
        assert None not in (row["started_at"], row["finished_at"])
        assert (row["train_cutoff"], row["val_cutoff"], row["test_cutoff"], row["anchor_date"]) == (
            date(2011, 8, 8), date(2011, 10, 3), date(2011, 11, 28), date(2011, 12, 4))
        assert len(row["data_hash"]) == 64
        assert {"python", "lightgbm", "xgboost"} <= set(row["lib_versions"])
    assert len({row["data_hash"] for row in found.values()}) == 1
    for algorithm in boosting.ALGORITHMS:
        row = found[algorithm]
        config = boosting.CONFIGS[row["hyperparams"]["config"]]
        assert row["feature_list"] == config.features
        assert row["model_path"] == f"experiment-{first}/{algorithm}{boosting.SUFFIX[algorithm]}"
        assert (tmp_path / row["model_path"]).is_file()
        assert row["metrics"]["validation"] == row["metrics"]["search"][config.name]
        assert len(row["metrics"]["search"]) == 12

    # 저장한 예측만 보고 지표를 다시 계산한다. 예측은 소수 둘째 자리까지 저장된다.
    table = pd.DataFrame(forecasts(db_engine, first))
    assert (table["target_week"] - table["origin_week"]).map(lambda d: d.days).eq(7).all()
    actual = weekly.rename(columns={"week_start": "target_week"})
    for algorithm, saved in table.groupby("algorithm"):
        assert (len(saved), saved["target_week"].max()) == (3 * 17, date(2011, 12, 5))
        merged = saved.merge(actual, on=["sku", "target_week"])
        validation = merged["target_week"] <= date(2011, 10, 3)
        for name, part in (("validation", merged[validation]), ("test", merged[~validation])):
            stored = found[algorithm]["metrics"][name]
            again = score(part["sold_units"], part["units"])
            assert len(part) == 24
            assert (stored["mae"], stored["wape"], stored["bias"]) == pytest.approx(
                (again.mae, again.wape, again.bias), abs=0.006)

    roles = {row["selection_role"]: name for name, row in found.items() if row["selection_role"]}
    assert set(roles) == {"ml_candidate", "baseline_candidate"}
    ml, base = (found[roles[role]]["metrics"] for role in ("ml_candidate", "baseline_candidate"))
    wins = all(ml[part]["wape"] < base[part]["wape"] for part in ("validation", "test"))
    assert {name for name, row in found.items() if row["is_eligible"]} == (
        set(roles.values()) if wins else {roles["baseline_candidate"]})


def test_the_scored_model_is_the_saved_model_and_learns_from_44_weeks(db_engine, weekly, tmp_path):
    store(db_engine, weekly)
    experiment_id = run(db_engine, tmp_path)
    table = build_features(weekly)
    known = table[table.target_week <= date(2011, 10, 3)]
    following = table[table.target_week > date(2011, 10, 3)]
    saved = pd.DataFrame(forecasts(db_engine, experiment_id))
    for algorithm in boosting.ALGORITHMS:
        config = boosting.CONFIGS[runs(db_engine, experiment_id)[algorithm]["hyperparams"]["config"]]
        expected = np.maximum(boosting.fit(algorithm, config, known).predict(following), 0)
        units = saved[(saved.algorithm == algorithm) & (saved.target_week > date(2011, 10, 3))]["units"]
        np.testing.assert_allclose(units, expected, atol=0.006)


def test_test_period_does_not_affect_selection(db_engine, weekly, tmp_path):
    def selected(experiment_id):
        return {name: (row["selection_role"], row["hyperparams"], row["metrics"]["validation"])
                for name, row in runs(db_engine, experiment_id).items()}

    store(db_engine, weekly)
    before = run(db_engine, tmp_path)
    changed = weekly.copy()
    changed.loc[changed.week_start > date(2011, 10, 3), "sold_units"] = 5000
    store(db_engine, changed)
    after = run(db_engine, tmp_path)
    assert selected(before) == selected(after)
    test = [runs(db_engine, e)["moving_avg_4w"]["metrics"]["test"] for e in (before, after)]
    assert test[0] != test[1]


def test_test_period_is_not_scored_before_candidates_are_saved(db_engine):
    experiment_id = register(db_engine)
    with pytest.raises(RuntimeError, match="후보"):
        score_test(db_engine, experiment_id, [1], {"lightgbm": [1]})
    with db_engine.begin() as conn:
        conn.execute(text("UPDATE model_runs SET selection_role = 'ml_candidate' WHERE algorithm = 'lightgbm'"))
    with pytest.raises(RuntimeError, match="후보"):
        score_test(db_engine, experiment_id, [1], {"lightgbm": [1]})
    with db_engine.begin() as conn:
        conn.execute(text("UPDATE model_runs SET selection_role = 'baseline_candidate' "
                          "WHERE algorithm = 'moving_avg_4w'"))
    assert score_test(db_engine, experiment_id, [1], {"lightgbm": [1]}) == {"lightgbm": Metrics(0, 0, 0)}


def test_negative_predictions_are_saved_as_zero_and_counted(db_engine, weekly, tmp_path, monkeypatch):
    store(db_engine, weekly)
    real_predict = boosting.Fitted.predict
    monkeypatch.setattr(boosting.Fitted, "predict", lambda self, table: real_predict(self, table) - 1e6)
    experiment_id = run(db_engine, tmp_path)
    assert experiment(db_engine, experiment_id)["status"] == "SUCCEEDED"
    for algorithm in boosting.ALGORITHMS:
        metrics = runs(db_engine, experiment_id)[algorithm]["metrics"]
        assert (metrics["validation"]["clipped"], metrics["test"]["clipped"], metrics["test"]["wape"]) == (24, 24, 1)
        units = [row["units"] for row in forecasts(db_engine, experiment_id) if row["algorithm"] == algorithm]
        assert units == [0] * (3 * 17)


@pytest.mark.parametrize("stage", ["tuning", "refit"])
def test_one_failing_model_fails_the_whole_experiment(db_engine, weekly, tmp_path, monkeypatch, stage):
    store(db_engine, weekly)
    with db_engine.begin() as conn:
        sql = "INSERT INTO training_experiments (status) VALUES ('SUCCEEDED') RETURNING experiment_id"
        old = conn.scalar(text(sql))
        active = conn.scalar(text(
            "INSERT INTO model_runs (experiment_id, algorithm, status, selection_role, is_eligible, is_active) "
            "VALUES (:e, 'moving_avg_4w', 'SUCCEEDED', 'baseline_candidate', true, true) RETURNING run_id"), {"e": old})
    real_fit = boosting.fit

    def fit(algorithm, config, table):
        if algorithm == "xgboost" and (stage == "tuning" or table["target_week"].max() > date(2011, 8, 8)):
            raise ValueError("학습 실패")
        return real_fit(algorithm, config, table)

    monkeypatch.setattr(boosting, "fit", fit)
    failed = run(db_engine, tmp_path)
    assert experiment(db_engine, failed) == {"status": "FAILED", "error": "xgboost: ValueError: 학습 실패"}
    found = runs(db_engine, failed)
    assert {name: row["error"] for name, row in found.items()} == {
        "naive_last_week": "EXPERIMENT_ABORTED", "moving_avg_4w": "EXPERIMENT_ABORTED",
        "lightgbm": "EXPERIMENT_ABORTED", "xgboost": "ValueError: 학습 실패"}
    for row in found.values():
        assert (row["state"], row["is_eligible"], row["metrics"]) == ("FAILED", False, None)
    assert forecasts(db_engine, failed) == []
    assert rows(db_engine, "SELECT run_id FROM model_runs WHERE is_active") == [{"run_id": active}]
    assert register(db_engine) > failed


def test_without_sales_data_the_experiment_fails(db_engine, tmp_path):
    failed = run(db_engine, tmp_path)
    assert experiment(db_engine, failed) == {"status": "FAILED", "error": "ValueError: 적재한 판매 데이터가 없음"}
    assert {row["error"] for row in runs(db_engine, failed).values()} == {"EXPERIMENT_ABORTED"}


def test_interrupted_experiment_marks_every_model(db_engine, tmp_path):
    experiment_id = register(db_engine)
    job = training_job(db_engine, tmp_path)
    with db_engine.connect() as conn:
        assert recover_interrupted(conn, [job]) == 0
        assert {row["state"] for row in runs(db_engine, experiment_id).values()} == {"QUEUED"}
        with conn.begin():
            conn.execute(text("UPDATE training_experiments SET status = 'RUNNING'"))
            job.on_status(conn, experiment_id, "RUNNING", None)
        assert {row["state"] for row in runs(db_engine, experiment_id).values()} == {"RUNNING"}
        assert recover_interrupted(conn, [job]) == 1
    assert {(row["state"], row["error"]) for row in runs(db_engine, experiment_id).values()} == {
        ("FAILED", "INTERRUPTED")}
