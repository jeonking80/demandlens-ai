from datetime import date

import pandas as pd
import pytest
from sqlalchemy import text

from tests.ml.test_train import store


@pytest.fixture
def staff(login, db_engine, weekly):
    store(db_engine, weekly)
    return login("staff")


def test_totals_match_the_weekly_table(staff, db_engine, weekly):
    body = staff.get("/api/dashboard").json()
    with db_engine.connect() as conn:
        units, gross, returned = conn.execute(text(
            "SELECT sum(sold_units), sum(gross_sales_gbp)::float, sum(return_units) FROM weekly_sales")).one()
    assert body["totals"] == {"sold_units": units, "gross_sales_gbp": pytest.approx(gross), "return_units": returned}
    assert units == weekly.sold_units.sum()
    assert (body["anchor_date"], body["currency"], body["product_count"]) == ("2011-12-04", "GBP", 3)
    assert body["available_weeks"] == body["period"] == {"start_week": "2010-12-06", "end_week": "2011-11-28"}
    assert (len(body["weekly"]), sum(row["sold_units"] for row in body["weekly"])) == (52, units)
    assert sum(row["sold_units"] for row in body["top_products"]) == units


def test_period_filter(staff, weekly):
    body = staff.get("/api/dashboard", params={"start_week": "2011-05-02", "end_week": "2011-05-16"}).json()
    part = weekly[weekly.week_start.between(date(2011, 5, 2), date(2011, 5, 16))]
    assert body["period"] == {"start_week": "2011-05-02", "end_week": "2011-05-16"}
    assert body["totals"]["sold_units"] == part.sold_units.sum()
    assert [row["week_start"] for row in body["weekly"]] == ["2011-05-02", "2011-05-09", "2011-05-16"]
    ranking = part.groupby("sku").sold_units.sum().sort_values(ascending=False)
    assert {row["sku"]: row["sold_units"] for row in body["top_products"]} == ranking.to_dict()
    assert [row["sold_units"] for row in body["top_products"]] == ranking.tolist()
    # 이번 주 비교는 조회 기간과 관계없이 기준일의 주를 쓴다.
    assert body["this_week"]["week_start"] == "2011-11-28"


@pytest.mark.parametrize("params", [
    {"start_week": "2011-05-03"}, {"end_week": "2011-05-08"}, {"start_week": "2011-05-09", "end_week": "2011-05-02"},
    {"start_week": "2010-11-29"}, {"end_week": "2011-12-05"}, {"start_week": "어제"},
])
def test_unusable_period_is_rejected(staff, params):
    response = staff.get("/api/dashboard", params=params)
    assert (response.status_code, response.json()["error"]["code"]) == (422, "INVALID_REQUEST")


def set_units(engine, **units):
    with engine.begin() as conn:
        for key, value in units.items():
            sku, week = key.split("_")
            conn.execute(text("UPDATE weekly_sales SET sold_units = :u WHERE sku = :s AND week_start = :w"),
                         {"u": value, "s": sku, "w": {"now": date(2011, 11, 28), "last": date(2011, 11, 21)}[week]})


def test_change_from_last_week(staff, db_engine):
    set_units(db_engine, A_now=150, A_last=100, B_now=7, B_last=0, LATE_now=30, LATE_last=100)
    body = staff.get("/api/dashboard").json()
    assert [(row["sku"], row["sold_units"], row["previous_units"], row["change_units"], row["change_pct"])
            for row in body["changes"]] == [
        ("A", 150, 100, 50, 50.0), ("B", 7, 0, 7, None), ("LATE", 30, 100, -70, -70.0)]
    assert body["changes"][0]["product_name"] == "NAME A"
    week = body["this_week"]
    assert (week["sold_units"], week["previous_units"], week["change_pct"]) == (187, 200, -6.5)

    set_units(db_engine, A_last=0, LATE_last=0)
    week = staff.get("/api/dashboard").json()["this_week"]
    assert (week["previous_units"], week["change_pct"]) == (0, None)


def test_without_data(login):
    response = login("staff").get("/api/dashboard")
    assert (response.status_code, response.json()["error"]["code"]) == (404, "NO_SALES_DATA")


def test_weekly_rows_are_sums_over_products(staff, weekly):
    body = staff.get("/api/dashboard").json()
    expected = weekly.groupby("week_start")[["sold_units", "gross_sales_gbp"]].sum()
    got = pd.DataFrame(body["weekly"]).set_index("week_start")
    assert got["sold_units"].tolist() == expected["sold_units"].tolist()
    assert got["gross_sales_gbp"].tolist() == pytest.approx(expected["gross_sales_gbp"].tolist())
