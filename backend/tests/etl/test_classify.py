import pandas as pd
import pytest

from app.etl.classify import classify


def rows(*items):
    columns = ["invoice_no", "sku", "quantity", "occurred_at", "unit_price"]
    df = pd.DataFrame(items, columns=columns)
    return df.assign(occurred_at=pd.to_datetime(df["occurred_at"]), country="United Kingdom")


def test_same_day_full_reversal_is_not_a_sale():
    df = rows(("541431", "23166", 74215, "2011-01-18 10:01", 1.04),
              ("C541433", "23166", -74215, "2011-01-18 10:17", 1.04))
    assert classify(df)["category"].tolist() == ["REVERSED_SALE", "REVERSED_CANCELLATION"]


def test_next_day_return_keeps_the_sale():
    df = rows(("1", "22384", 100, "2011-01-18 10:00", 1.0),
              ("C2", "22384", -100, "2011-01-19 10:00", 1.0))
    assert classify(df)["category"].tolist() == ["SALE", "CANCELLATION"]


def test_cancellation_reverses_only_the_latest_earlier_sale():
    df = rows(("1", "22384", 100, "2011-01-18 09:00", 1.0),
              ("2", "22384", 100, "2011-01-18 09:30", 1.0),
              ("C3", "22384", -100, "2011-01-18 10:00", 1.0),
              ("4", "22384", 100, "2011-01-18 11:00", 1.0))
    assert classify(df)["category"].tolist() == ["SALE", "REVERSED_SALE", "REVERSED_CANCELLATION", "SALE"]


def test_small_same_day_cancellation_is_treated_as_a_return():
    df = rows(("1", "22384", 99, "2011-01-18 09:00", 1.0),
              ("C2", "22384", -99, "2011-01-18 10:00", 1.0))
    assert classify(df)["category"].tolist() == ["SALE", "CANCELLATION"]


def test_non_product_cancellation_is_not_a_return():
    df = rows(("C1", "POST", -1, "2011-01-18 09:00", 18.0))
    assert classify(df)["category"].tolist() == ["NON_PRODUCT_CANCELLATION"]


def test_one_sale_is_reversed_only_once():
    df = rows(("1", "22384", 100, "2011-01-18 09:00", 1.0),
              ("C2", "22384", -100, "2011-01-18 10:00", 1.0),
              ("C3", "22384", -100, "2011-01-18 11:00", 1.0))
    assert classify(df)["category"].tolist() == ["REVERSED_SALE", "REVERSED_CANCELLATION", "CANCELLATION"]


def test_cancellation_in_the_same_minute_is_paired():
    df = rows(("1", "22384", 100, "2011-01-18 09:00", 1.0),
              ("C2", "22384", -100, "2011-01-18 09:00", 1.0))
    assert classify(df)["category"].tolist() == ["REVERSED_SALE", "REVERSED_CANCELLATION"]


@pytest.mark.parametrize("changed", [{"unit_price": 2.0}, {"sku": "22385"}, {"quantity": -101}, {"country": "France"}])
def test_pair_needs_every_field_to_match(changed):
    df = rows(("1", "22384", 100, "2011-01-18 09:00", 1.0),
              ("C2", "22384", -100, "2011-01-18 10:00", 1.0))
    for column, value in changed.items():
        df.loc[1, column] = value
    assert classify(df)["category"].tolist() == ["SALE", "CANCELLATION"]


@pytest.mark.parametrize("row,category", [
    (("A563185", "B", 1, "2011-08-12 14:50", 11062.06), "OTHER_INVOICE"),
    (("1", "DOT", 1, "2011-01-18 09:00", 5.0), "NON_PRODUCT"),
    (("1", "85099BB", 1, "2011-01-18 09:00", 5.0), "SALE"),
    (("1", "22384", 0, "2011-01-18 09:00", 5.0), "NON_POSITIVE_QUANTITY"),
    (("1", "22384", -3, "2011-01-18 09:00", 0.0), "NON_POSITIVE_QUANTITY"),
    (("1", "22384", 1, "2011-01-18 09:00", 0.0), "NON_POSITIVE_PRICE"),
])
def test_first_matching_rule_wins(row, category):
    assert classify(rows(row))["category"].tolist() == [category]
