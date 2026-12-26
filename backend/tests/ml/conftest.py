from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

FIRST_WEEK, WEEKS = date(2010, 12, 6), 52


@pytest.fixture
def weekly() -> pd.DataFrame:
    """품목 3개, 52주. LATE는 열 번째 주에 처음 팔린다. 판매가 0인 주도 섞는다."""
    rng = np.random.default_rng(7)
    rows = [
        (sku, FIRST_WEEK + timedelta(weeks=week), units, round(units * price, 2))
        for sku, first, price in (("A", 0, 1.25), ("B", 0, 4.0), ("LATE", 9, 0.85))
        for week in range(first, WEEKS)
        for units in [0 if week > first and week % 11 == 5 else int(rng.integers(1, 500))]
    ]
    return pd.DataFrame(rows, columns=["sku", "week_start", "sold_units", "gross_sales_gbp"])
