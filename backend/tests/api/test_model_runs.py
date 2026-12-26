from sqlalchemy import text

URL = "/api/admin/model-runs"


def test_lookup_uses_the_experiment_id(login, db_engine):
    admin = login("admin")
    first = admin.post(URL)
    assert first.status_code == 202
    assert admin.post(URL).json()["error"]["code"] == "JOB_ALREADY_ACTIVE"
    with db_engine.begin() as conn:
        conn.execute(text("UPDATE training_experiments SET status = 'FAILED', error = 'INTERRUPTED'"))
        # 거절된 등록은 하위 행도 남기지 않는다.
        assert conn.scalar(text("SELECT count(*) FROM model_runs")) == 4
    second = admin.post(URL).json()
    assert len(set(second["run_ids"])) == 4
    assert second["experiment_id"] not in second["run_ids"]
    assert not set(second["run_ids"]) & set(first.json()["run_ids"])

    body = admin.get(f"{URL}/{second['experiment_id']}").json()
    assert (body["experiment_id"], body["status"], body["error"]) == (second["experiment_id"], "QUEUED", None)
    assert [run["run_id"] for run in body["runs"]] == second["run_ids"]
    assert [run["algorithm"] for run in body["runs"]] == ["naive_last_week", "moving_avg_4w", "lightgbm", "xgboost"]
    assert body["runs"][0] == {
        "run_id": second["run_ids"][0], "algorithm": "naive_last_week", "status": "QUEUED", "error": None,
        "metrics": None, "selection_role": None, "is_eligible": False, "is_active": False}
    listed = admin.get(URL).json()
    assert [item["experiment_id"] for item in listed] == [second["experiment_id"], first.json()["experiment_id"]]
    assert listed[0] == body


def test_unknown_experiment(login):
    response = login("admin").get(f"{URL}/999")
    assert (response.status_code, response.json()["error"]["code"]) == (404, "JOB_NOT_FOUND")
