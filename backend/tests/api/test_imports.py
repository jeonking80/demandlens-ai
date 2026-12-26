import threading

import pytest
from sqlalchemy import text

from app.jobs.registry import job_specs
from app.jobs.worker import Worker
from tests.etl.factory import write_xlsx
from tests.jobs.test_worker import ITEMS, wait_for


@pytest.fixture
def admin(login, settings):
    write_xlsx(settings.data_dir / "a.xlsx", *ITEMS)
    return login("admin")


def submit(session, name="a.xlsx"):
    return session.post("/api/admin/imports", json={"file_name": name})


def test_import_runs_to_completion(admin, db_engine, settings):
    response = submit(admin)
    assert response.status_code == 202
    job = response.json()["job_id"]
    assert admin.get(f"/api/admin/imports/{job}").json()["status"] == "QUEUED"

    worker = Worker(db_engine, job_specs(db_engine, settings.data_dir, settings.model_dir), poll_s=0.02)
    thread = threading.Thread(target=worker.run_blocking, daemon=True)
    thread.start()
    wait_for(lambda: admin.get(f"/api/admin/imports/{job}").json()["status"] in ("SUCCEEDED", "FAILED"))
    worker.stop()
    thread.join(10)

    body = admin.get(f"/api/admin/imports/{job}").json()
    assert (body["status"], body["source_rows"], body["accepted_rows"], body["error"]) == ("SUCCEEDED", 2, 2, None)
    assert [row["job_id"] for row in admin.get("/api/admin/imports").json()] == [job]
    with db_engine.connect() as conn:
        assert conn.scalars(text("SELECT sku FROM inventory_scenarios")).all() == ["22384"]


@pytest.mark.parametrize("name", ["../a.xlsx", "..\\a.xlsx", "/etc/a.xlsx", "C:a.xlsx", "sub/a.xlsx", "a.csv", "",
                                  "a\x00.xlsx", "x" * 300 + ".xlsx"])
def test_only_plain_xlsx_names_are_accepted(admin, db_engine, name):
    response = submit(admin, name)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    with db_engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM import_runs")) == 0


def test_missing_file_and_unknown_job(admin):
    assert submit(admin, "none.xlsx").json()["error"]["code"] == "FILE_NOT_FOUND"
    response = admin.get("/api/admin/imports/999")
    assert (response.status_code, response.json()["error"]["code"]) == (404, "JOB_NOT_FOUND")


def test_simultaneous_requests_register_one_job(admin, login, db_engine):
    sessions = [login("admin") for _ in range(4)]
    barrier, codes = threading.Barrier(4), []

    def send(session):
        barrier.wait()
        response = submit(session)
        codes.append(response.json().get("error", {}).get("code", response.status_code))

    threads = [threading.Thread(target=send, args=(session,)) for session in sessions]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(codes, key=str) == [202] + ["JOB_ALREADY_ACTIVE"] * 3
    with db_engine.begin() as conn:
        assert conn.scalar(text("SELECT count(*) FROM import_runs")) == 1
        conn.execute(text("UPDATE import_runs SET status = 'FAILED'"))
    assert submit(admin).status_code == 202


def test_errors_share_one_format(client):
    for response in (client.get("/api/nothing"), client.put("/api/auth/login")):
        assert set(response.json()) == {"error"}
        assert set(response.json()["error"]) == {"code", "message"}
