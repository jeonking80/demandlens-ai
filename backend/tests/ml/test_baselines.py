from app.ml.baselines import BASELINES
from app.ml.features import build_features


def test_baselines_use_only_recent_sales(weekly):
    table = build_features(weekly)
    predicted = {name: predict(table) for name, predict in BASELINES.items()}
    assert set(predicted) == {"naive_last_week", "moving_avg_4w"}
    sales = weekly.set_index(["sku", "week_start"])["sold_units"]
    for i, (sku, week) in enumerate(zip(table["sku"], table["target_week"], strict=True)):
        before = sales[sku][lambda s, week=week: s.index < week].iloc[-4:]
        assert predicted["naive_last_week"][i] == before.iloc[-1]
        assert predicted["moving_avg_4w"][i] == before.mean()
