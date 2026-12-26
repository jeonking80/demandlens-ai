from datetime import date, timedelta

import pandas as pd
import pytest
from sqlalchemy import text

from app.ml.features import FEATURES, build_features, load_weekly


def one_product(*weeks) -> pd.DataFrame:
    first = date(2010, 12, 6)
    rows = [("A", first + timedelta(weeks=i), units, gross) for i, (units, gross) in enumerate(weeks)]
    return pd.DataFrame(rows, columns=["sku", "week_start", "sold_units", "gross_sales_gbp"])


def test_values_by_hand():
    table = build_features(one_product((10, 10.0), (20, 40.0), (40, 60.0), (0, 0.0), (90, 90.0)))
    assert list(table.columns) == ["sku", "target_week", "y", *FEATURES]
    # 앞의 4주는 이전 4주 기록이 없어 빠지고, 다섯째 주와 아직 오지 않은 다음 주가 남는다.
    first, following = table.to_dict("records")
    assert first == {"sku": "A", "target_week": date(2011, 1, 3), "y": 90, "lag_1": 0, "lag_2": 40, "lag_4": 10,
                     "ma_4": 17.5, "diff_1": -40, "avg_price_prior": 1.5, "month": 1, "iso_week": 1}
    assert pd.isna(following.pop("y"))
    assert following == {"sku": "A", "target_week": date(2011, 1, 10), "lag_1": 90, "lag_2": 0, "lag_4": 20,
                         "ma_4": 37.5, "diff_1": 90, "avg_price_prior": 1.0, "month": 1, "iso_week": 2}


def test_products_do_not_mix_and_input_order_does_not_matter(weekly):
    table = build_features(weekly)
    alone = pd.concat([build_features(weekly[weekly.sku == sku]) for sku in ("A", "B", "LATE")], ignore_index=True)
    pd.testing.assert_frame_equal(table, alone)
    pd.testing.assert_frame_equal(table, build_features(weekly.sample(frac=1, random_state=1)))


def test_first_four_weeks_of_each_product_are_dropped(weekly):
    table = build_features(weekly)
    first_target = table.groupby("sku")["target_week"].min().to_dict()
    assert first_target == {"A": date(2011, 1, 3), "B": date(2011, 1, 3), "LATE": date(2011, 3, 7)}
    assert not table[FEATURES].isna().any().any()


def test_missing_week_is_rejected(weekly):
    with pytest.raises(ValueError, match="빠진 주"):
        build_features(weekly[weekly.week_start != date(2011, 5, 2)])


def test_load_weekly_reads_what_features_need(conn, weekly):
    conn.execute(text("INSERT INTO products (sku, name) VALUES ('A', 'a'), ('B', 'b'), ('LATE', 'l')"))
    conn.execute(text("INSERT INTO weekly_sales (sku, week_start, sold_units, gross_sales_gbp) "
                      "VALUES (:sku, :week_start, :sold_units, :gross_sales_gbp)"), weekly.to_dict("records"))
    pd.testing.assert_frame_equal(build_features(load_weekly(conn)), build_features(weekly))
