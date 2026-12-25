"""원본 거래행을 한 번씩만 분류한다."""

from collections import defaultdict

import pandas as pd

PRODUCT_CODE = r"\d{5}[A-Z]{0,2}"
MIN_REVERSAL_UNITS = 100  # 이보다 작은 취소는 다른 고객의 판매와 잘못 짝지어질 위험이 커서 반품으로 본다
MATCH_KEYS = ["day", "sku", "units", "unit_price", "country"]


def classify(df: pd.DataFrame) -> pd.DataFrame:
    """`category` 열을 추가한다. 필요한 열: invoice_no, sku, quantity, occurred_at, unit_price, country."""
    cancelled = df["invoice_no"].str.startswith("C")
    product = df["sku"].str.fullmatch(PRODUCT_CODE)
    rules = [  # 처음 맞는 규칙 하나만 적용한다
        ("NON_PRODUCT_CANCELLATION", cancelled & ~product),
        ("CANCELLATION", cancelled),
        ("OTHER_INVOICE", ~df["invoice_no"].str.fullmatch(r"\d+")),
        ("NON_PRODUCT", ~product),
        ("NON_POSITIVE_QUANTITY", df["quantity"] <= 0),
        ("NON_POSITIVE_PRICE", df["unit_price"] <= 0),
    ]
    category = pd.Series("SALE", index=df.index)
    for name, matches in reversed(rules):
        category[matches] = name

    sales, cancellations = _pair_same_day_reversals(df, category)
    category[sales] = "REVERSED_SALE"
    category[cancellations] = "REVERSED_CANCELLATION"
    return df.assign(category=category)


def _pair_same_day_reversals(df: pd.DataFrame, category: pd.Series) -> tuple[list, list]:
    """당일 전량 취소를 취소 직전의 판매와 1:1로 짝짓고, 양쪽의 행 번호를 돌려준다."""
    large = df[df["quantity"].abs() >= MIN_REVERSAL_UNITS]
    large = large.assign(day=large["occurred_at"].dt.normalize(), units=large["quantity"].abs())
    large = large.sort_values("occurred_at", kind="stable")

    def candidates(name: str):
        return large[category[large.index] == name][["occurred_at", *MATCH_KEYS]].itertuples(name=None)

    open_sales = defaultdict(list)
    for index, at, *key in candidates("SALE"):
        open_sales[tuple(key)].append((at, index))

    sales, cancellations = [], []
    for index, at, *key in candidates("CANCELLATION"):
        # 시각은 분 단위로만 기록돼 있어 같은 분의 판매도 먼저 일어난 것으로 본다.
        earlier = [sale for sale in open_sales[tuple(key)] if sale[0] <= at]
        if earlier:
            open_sales[tuple(key)].remove(earlier[-1])
            sales.append(earlier[-1][1])
            cancellations.append(index)
    return sales, cancellations
