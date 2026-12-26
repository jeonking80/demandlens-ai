from datetime import date

import pandas as pd

from app.ml.features import build_features


def test_future_values_never_reach_features(weekly):
    t = date(2011, 9, 5)
    tampered = weekly.copy()
    future = tampered.week_start >= t
    tampered.loc[future, ["sold_units", "gross_sales_gbp"]] = 9999
    cols = [c for c in build_features(weekly).columns if c != "y"]
    a = build_features(weekly).query("target_week <= @t")[cols]
    b = build_features(tampered).query("target_week <= @t")[cols]
    assert len(a) > 0
    pd.testing.assert_frame_equal(a, b)
    # 바꾼 값이 그다음 주 특성에는 반영돼야 위 비교가 의미 있다.
    assert (build_features(tampered).query("target_week > @t").groupby("sku")["lag_1"].first() == 9999).all()


def test_features_do_not_depend_on_whether_the_future_exists(weekly):
    """다음 주 예측에 쓰는 행은, 그 주가 지난 뒤 학습에 쓰는 행과 같다."""
    t = date(2011, 9, 5)
    cols = [c for c in build_features(weekly).columns if c != "y"]
    known = build_features(weekly).query("target_week == @t")[cols].reset_index(drop=True)
    cut = build_features(weekly[weekly.week_start < t]).query("target_week == @t")
    assert (len(cut), cut["y"].isna().all()) == (3, True)
    pd.testing.assert_frame_equal(cut[cols].reset_index(drop=True), known)
