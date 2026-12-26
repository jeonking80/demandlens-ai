"""판매 확인 → 예측 → 발주 검토를 API만으로 이어 본다."""

import pytest
from sqlalchemy import text

from app.replenishment import rebuild_inventory
from tests.ml.test_train import run, store

PREVIEW = "/api/replenishment/preview"
STOCK = {"available_units": 70, "inbound_units": 30, "safety_stock": 20}


@pytest.fixture
def sales(db_engine, clean_db, weekly):
    store(db_engine, weekly)
    with db_engine.begin() as conn:
        rebuild_inventory(conn)
        conn.execute(text("INSERT INTO products (sku, name) VALUES ('OTHER', '분석 대상이 아닌 상품')"))


@pytest.fixture
def adopted(sales, login, db_engine, tmp_path):
    """실제로 학습한 실험의 기준 후보를 채택한다."""
    experiment = run(db_engine, tmp_path)
    admin = login("admin")
    found = admin.get(f"/api/admin/model-runs/{experiment}").json()["runs"]
    run_id = next(row["run_id"] for row in found if row["selection_role"] == "baseline_candidate")
    assert admin.post(f"/api/admin/model-runs/{run_id}/activate").status_code == 200
    return run_id


def reviews(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT * FROM replenishment_reviews ORDER BY review_id")).mappings().all()


def code(response):
    return response.status_code, response.json()["error"]["code"]


def test_from_sales_to_review(adopted, login, db_engine, weekly):
    staff = login("staff")
    assert staff.get("/api/products").json() == [
        {"sku": sku, "product_name": f"NAME {sku}"} for sku in ("A", "B", "LATE")]
    sku = staff.get("/api/dashboard").json()["changes"][0]["sku"]

    product = staff.get(f"/api/products/{sku}").json()
    sold = weekly[weekly.sku == sku]
    assert (product["product_name"], product["anchor_date"]) == (f"NAME {sku}", "2011-12-04")
    assert [row["sold_units"] for row in product["history"]] == sold.sold_units.tolist()
    assert product["inventory"]["is_virtual"] is True
    model = product["model"]
    assert (model["run_id"], model["target_week"]) == (adopted, "2011-12-05")
    assert [row["target_week"] for row in model["forecasts"]][-1] == "2011-12-05"
    assert len(model["forecasts"]) == 17
    assert [row["algorithm"] for row in model["comparison"]] == [
        "naive_last_week", "moving_avg_4w", "lightgbm", "xgboost"]
    assert [row["run_id"] for row in model["comparison"] if row["is_active"]] == [adopted]
    assert set(model["comparison"][0]["test"]) == {"mae", "wape", "bias", "clipped"}

    predicted = model["forecasts"][-1]["predicted_units"]
    response = staff.post(PREVIEW, json={"sku": sku, **STOCK})
    assert response.status_code == 200
    body = response.json()
    assert (body["run_id"], body["predicted_units"], body["is_virtual"]) == (adopted, predicted, True)
    assert body["suggested_order_units"] == max(0, -int(-(predicted + 20 - 70 - 30) // 1))
    saved, = reviews(db_engine)
    assert (saved["review_id"], saved["forecast_run_id"], str(saved["anchor_date"]), float(saved["predicted_units"]),
            saved["suggested_order_units"]) == (
        body["review_id"], adopted, "2011-12-04", predicted, body["suggested_order_units"])


def test_without_an_adopted_model(sales, login, db_engine):
    staff = login("staff")
    product = staff.get("/api/products/A").json()
    assert (product["model"], len(product["history"])) == (None, 52)
    assert code(staff.post(PREVIEW, json={"sku": "A", **STOCK})) == (409, "NO_ACTIVE_MODEL")
    assert reviews(db_engine) == []


def test_unknown_product(adopted, login):
    staff = login("staff")
    for sku in ("NONE", "OTHER"):
        assert code(staff.get(f"/api/products/{sku}")) == (404, "PRODUCT_NOT_FOUND")
        assert code(staff.post(PREVIEW, json={"sku": sku, **STOCK})) == (404, "PRODUCT_NOT_FOUND")


@pytest.mark.parametrize("change", [
    {"available_units": -1}, {"inbound_units": -1}, {"safety_stock": -1}, {"available_units": None},
    {"available_units": 1.5}, {"available_units": "70"}, {"available_units": 10**12}, {"predicted_units": 5},
])
def test_unusable_input_is_rejected(sales, login, db_engine, change):
    body = {"sku": "A", **STOCK, **change}
    assert code(login("staff").post(PREVIEW, json=body)) == (422, "INVALID_REQUEST")
    assert reviews(db_engine) == []


@pytest.mark.parametrize("missing", ["sku", *STOCK])
def test_missing_input_is_rejected(sales, login, missing):
    body = {key: value for key, value in {"sku": "A", **STOCK}.items() if key != missing}
    assert code(login("staff").post(PREVIEW, json=body)) == (422, "INVALID_REQUEST")
