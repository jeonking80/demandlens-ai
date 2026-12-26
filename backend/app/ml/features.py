"""한 주 앞 판매량을 예측하는 입력값. 예측 대상 주의 달력을 빼면 모두 그 전 주까지의 기록만 쓴다."""

from datetime import timedelta

import pandas as pd
from sqlalchemy import Connection, text

FEATURES = ["lag_1", "lag_2", "lag_4", "ma_4", "diff_1", "avg_price_prior", "month", "iso_week"]


def load_weekly(conn: Connection) -> pd.DataFrame:
    return pd.read_sql(text("SELECT sku, week_start, sold_units, gross_sales_gbp FROM weekly_sales"), conn)


def build_features(weekly: pd.DataFrame) -> pd.DataFrame:
    """품목·주마다 한 행. 마지막 기록 다음 주도 `y`가 빈 행으로 넣어 같은 방식으로 예측한다.

    첫 판매 후 4주가 안 된 행은 이전 기록이 모자라므로 뺀다.
    """
    columns = ["sku", "target_week", "y", "gross"]
    known = weekly[["sku", "week_start", "sold_units", "gross_sales_gbp"]].set_axis(columns, axis=1)
    upcoming = known.groupby("sku", as_index=False)["target_week"].max()
    upcoming["target_week"] += timedelta(weeks=1)
    rows = pd.concat([known, upcoming]).sort_values(["sku", "target_week"], ignore_index=True)

    by_sku = rows.groupby("sku")
    week = pd.to_datetime(rows["target_week"])
    # 행 하나가 한 주여야 shift가 정확히 그만큼 앞의 주를 가리킨다.
    if not week.groupby(rows["sku"]).diff().dropna().eq(pd.Timedelta(weeks=1)).all():
        raise ValueError("주간 판매 기록에 빠진 주나 겹친 주가 있다")

    units = by_sku["y"]
    for weeks in (1, 2, 4):
        rows[f"lag_{weeks}"] = units.shift(weeks)
    rows["ma_4"] = sum(units.shift(weeks) for weeks in (1, 2, 3, 4)) / 4
    rows["diff_1"] = rows["lag_1"] - rows["lag_2"]
    # 판매가 없던 주에는 단가를 알 수 없으므로 가장 최근에 팔린 주의 평균 단가를 쓴다.
    price = (rows["gross"] / rows["y"]).where(rows["y"] > 0)
    rows["avg_price_prior"] = price.groupby(rows["sku"]).ffill().groupby(rows["sku"]).shift(1)
    rows["month"] = week.dt.month
    rows["iso_week"] = week.dt.isocalendar().week.astype("int64")
    return rows.dropna(subset=["lag_4"])[["sku", "target_week", "y", *FEATURES]].reset_index(drop=True)
