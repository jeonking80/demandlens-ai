from datetime import date

from sqlalchemy import text

from app.etl.load import parse_file, store_sales
from app.etl.weekly import anchor_date, rebuild_weekly
from tests.etl.factory import write_xlsx
from tests.etl.test_load import new_job


def build(conn, tmp_path, *items):
    store_sales(conn, parse_file(write_xlsx(tmp_path / "w.xlsx", *items)), new_job(conn))
    rebuild_weekly(conn)
    found = conn.execute(text("SELECT sku, week_start, sold_units, gross_sales_gbp, return_units "
                              "FROM weekly_sales ORDER BY sku, week_start"))
    return [(sku, str(week), sold, float(gross), returned) for sku, week, sold, gross, returned in found]


def test_partial_weeks_are_dropped_and_gaps_are_zero(conn, tmp_path):
    result = build(conn, tmp_path,
                   ("1", "10001", 9, "2010-12-01 09:00", 1.0),   # 수요일에 시작한 불완전한 주
                   ("2", "10001", 2, "2010-12-06 00:00", 1.5),   # 월요일 0시는 그 주에 들어감
                   ("3", "10002", 3, "2010-12-19 23:59", 1.0),   # 일요일 밤까지 그 주에 들어감
                   ("4", "10001", 4, "2010-12-22 09:00", 1.0),
                   ("5", "10001", 8, "2010-12-29 09:00", 1.0))   # 수요일에 끝난 불완전한 주
    assert result == [
        ("10001", "2010-12-06", 2, 3.0, 0),
        ("10001", "2010-12-13", 0, 0.0, 0),
        ("10001", "2010-12-20", 4, 4.0, 0),
        ("10002", "2010-12-13", 3, 3.0, 0),   # 첫 판매 주부터만 채움
        ("10002", "2010-12-20", 0, 0.0, 0),
    ]
    assert anchor_date(conn) == date(2010, 12, 26)


def test_a_week_ending_on_sunday_is_complete(conn, tmp_path):
    build(conn, tmp_path, ("1", "10001", 1, "2010-12-06 09:00", 1.0), ("2", "10001", 1, "2010-12-12 09:00", 1.0))
    assert anchor_date(conn) == date(2010, 12, 12)


def test_paired_cancellation_is_not_a_return(conn, tmp_path):
    result = build(conn, tmp_path,
                   ("1", "10001", 20, "2010-12-06 09:00", 1.0),
                   ("2", "10001", 100, "2010-12-07 09:00", 1.0),
                   ("C3", "10001", -100, "2010-12-07 10:00", 1.0),
                   ("C4", "10001", -5, "2010-12-08 10:00", 1.0),
                   ("5", "10001", 1, "2010-12-12 10:00", 1.0))
    assert result == [("10001", "2010-12-06", 21, 21.0, 5)]


def test_top_50_ignores_sales_after_the_training_period(conn, tmp_path):
    items = [(str(i), f"{10000 + i}", 100 + i, "2011-08-08 09:00", 1.0) for i in range(51)]  # 10000이 51위
    items += [("900", "10000", 99999, "2011-08-15 09:00", 1.0), ("901", "10001", 1, "2011-08-21 09:00", 1.0)]
    skus = {row[0] for row in build(conn, tmp_path, *items)}
    assert len(skus) == 50
    assert "10000" not in skus
    active = set(conn.scalars(text("SELECT sku FROM products WHERE active")))
    assert active == skus
    assert conn.scalar(text("SELECT count(*) FROM products")) == 51
