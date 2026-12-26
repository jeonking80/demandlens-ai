"""실제 원본으로 건수와 합계를 대조한다. 실행: pytest -m real_data -s

합계는 적재 코드와 별개로 원본을 다시 읽어 pandas로 계산한다.
"""

from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import date
from multiprocessing import get_context
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import text

from app.etl.load import ImportRejected, parse_file, store_sales
from app.etl.weekly import anchor_date, rebuild_weekly
from app.ml.baselines import BASELINES
from app.ml.features import build_features, load_weekly
from app.ml.metrics import score
from app.ml.split import split_rows
from tests.conftest import empty_tables
from tests.etl.test_load import new_job
from tests.ml.test_train import experiment, forecasts, run, runs

SOURCE = Path(__file__).parents[2] / "data" / "raw" / "online_retail.xlsx"
pytestmark = [pytest.mark.real_data, pytest.mark.skipif(not SOURCE.exists(), reason="원본 파일이 없음")]


def read_independently() -> pd.DataFrame:
    df = pd.read_excel(SOURCE, usecols=["InvoiceNo", "StockCode", "Quantity", "InvoiceDate", "UnitPrice"])
    df["row_no"] = range(2, len(df) + 2)
    invoice, code = df["InvoiceNo"].astype(str), df["StockCode"].astype(str).str.strip().str.upper()
    product = code.str.match(r"^\d{5}[A-Z]{0,2}$")
    df["code"] = code
    df["kind"] = None
    df.loc[invoice.str.match(r"^\d+$") & product & (df["Quantity"] > 0) & (df["UnitPrice"] > 0), "kind"] = "sale"
    df.loc[invoice.str.startswith("C") & product, "kind"] = "cancel"
    df["mills"] = df["Quantity"] * (df["UnitPrice"] * 1000).round().astype("int64")  # 1/1000파운드 단위 정수
    return df


@pytest.fixture(scope="module")
def loaded(db_engine):
    # 파일 하나를 읽는 데 20초 넘게 걸려 두 번 읽기를 동시에 한다.
    with ProcessPoolExecutor(1, mp_context=get_context("spawn")) as pool:
        independent = pool.submit(read_independently)
        parsed = parse_file(SOURCE)
        raw = independent.result()
    try:
        with db_engine.begin() as conn:  # 학습은 다른 연결로 읽으므로 커밋해 둔다
            result = store_sales(conn, parsed, new_job(conn))
            rebuild_weekly(conn)
        with db_engine.connect() as conn:
            yield conn, parsed, result, raw
    finally:
        empty_tables(db_engine)


def test_counts_match_the_plan(loaded):
    _, parsed, result, _ = loaded
    assert parsed.rows["category"].value_counts().to_dict() == {
        "SALE": 527_644,
        "REVERSED_SALE": 81,
        "REVERSED_CANCELLATION": 81,
        "CANCELLATION": 8_623,
        "NON_PRODUCT_CANCELLATION": 584,
        "NON_PRODUCT": 2_408,
        "NON_POSITIVE_QUANTITY": 1_324,
        "NON_POSITIVE_PRICE": 1_161,
        "OTHER_INVOICE": 3,
    }
    assert (result.source_rows, result.accepted_rows, result.inserted_rows) == (541_909, 536_429, 536_429)


def test_line_totals_match_the_source(loaded):
    conn, _, _, raw = loaded
    sql = """SELECT transaction_type, count(*), sum(quantity)::bigint, (sum(quantity * unit_price_gbp) * 1000)::bigint
             FROM sales_lines GROUP BY 1"""
    db = {kind: (count, units, mills) for kind, count, units, mills in conn.execute(text(sql))}
    print("\nsales_lines:", db)
    for kind, types in (("sale", ("SALE", "REVERSED_SALE")), ("cancel", ("RETURN", "REVERSED_RETURN"))):
        source = raw[raw["kind"] == kind]
        stored = tuple(sum(db[name][i] for name in types) for i in range(3))
        assert stored == (len(source), source["Quantity"].sum(), source["mills"].sum())
    assert db["REVERSED_SALE"][1:] == tuple(-value for value in db["REVERSED_RETURN"][1:])
    assert db["REVERSED_SALE"][1] == 167_400


def test_weekly_totals_match_the_source(loaded):
    conn, _, _, raw = loaded
    paired = conn.scalars(text("SELECT split_part(source_row_key, ':', 2)::int FROM sales_lines "
                               "WHERE transaction_type LIKE 'REVERSED%'")).all()
    rows = raw[raw["kind"].notna() & ~raw["row_no"].isin(paired)]
    rows = rows.assign(week=rows["InvoiceDate"].dt.to_period("W-SUN").dt.start_time.dt.date)
    rows = rows[rows["week"].between(date(2010, 12, 6), date(2011, 11, 28))]
    sales, cancels = rows[rows["kind"] == "sale"], rows[rows["kind"] == "cancel"]
    top = sales[sales["week"] <= date(2011, 8, 8)].groupby("code")["Quantity"].sum().nlargest(50).index

    db = pd.DataFrame(conn.execute(text("SELECT * FROM weekly_sales")).mappings())
    print("\nweekly_sales:", len(db), db[["sold_units", "gross_sales_gbp", "return_units"]].sum().to_dict())
    assert set(db["sku"]) == set(top)
    assert ("22384" in set(top), "23166" in set(top)) == (True, False)
    assert (db["week_start"].nunique(), len(db), db["return_units"].sum()) == (52, 2_543, 14_917)

    keys = ["code", "week"]
    db = db.set_index(["sku", "week_start"]).rename_axis(keys)
    for column, source in (
        ("sold_units", sales.groupby(keys)["Quantity"].sum()),
        ("return_units", -cancels.groupby(keys)["Quantity"].sum()),
        ("gross_sales_gbp", sales.groupby(keys)["mills"].sum() / 1000),
    ):
        source = source[source.index.get_level_values("code").isin(top)]
        assert not set(source.index) - set(db.index)
        difference = db[column].astype(float) - source.reindex(db.index, fill_value=0)
        assert difference.abs().max() < 0.0051  # 판매액은 칸마다 펜스 단위로 반올림한다
    assert anchor_date(conn) == date(2011, 12, 4)


def test_baseline_validation_scores(loaded):
    """검증 구간만 채점한다. 테스트 구간은 후보를 확정한 뒤 한 번만 채점한다."""
    conn, *_ = loaded
    parts = split_rows(build_features(load_weekly(conn)))
    print("\nrows:", {name: len(part) for name, part in parts._asdict().items()})
    assert [len(part) for part in parts] == [1_543, 400, 400, 50]

    # 특성 코드를 거치지 않고 품목 x 주 표에서 다시 계산한다.
    table = pd.DataFrame(conn.execute(text("SELECT sku, week_start, sold_units FROM weekly_sales")).mappings())
    table = table.pivot(index="week_start", columns="sku", values="sold_units").astype(float).sort_index()
    weeks = slice(date(2011, 8, 15), date(2011, 10, 3))
    actual = table.loc[weeks]
    expected = {"naive_last_week": table.shift(1).loc[weeks],
                "moving_avg_4w": table.rolling(4).mean().shift(1).loc[weeks]}
    for name, predict in BASELINES.items():
        result = score(parts.validation["y"], predict(parts.validation))
        print(name, result)
        error = (expected[name] - actual).to_numpy()
        total = actual.to_numpy().sum()
        assert (result.mae, result.wape, result.bias) == pytest.approx(
            (abs(error).mean(), abs(error).sum() / total, error.sum() / total))


def product_wape(rows) -> pd.Series:
    error = (rows["units"] - rows["sold_units"]).abs().groupby(rows["sku"]).sum()
    return (error / rows.groupby("sku")["sold_units"].sum()).sort_values()


def test_experiment_on_real_sales(loaded, db_engine, tmp_path):
    conn, *_ = loaded
    experiment_id = run(db_engine, tmp_path)
    assert experiment(db_engine, experiment_id) == {"status": "SUCCEEDED", "error": None}

    found = runs(db_engine, experiment_id)
    sales = pd.DataFrame(conn.execute(text("SELECT sku, week_start AS target_week, sold_units "
                                           "FROM weekly_sales")).mappings())
    saved = pd.DataFrame(forecasts(db_engine, experiment_id))
    print("\ndata_hash:", found["lightgbm"]["data_hash"])
    for algorithm, rows in saved.groupby("algorithm"):
        info = found[algorithm]
        print(f"\n{algorithm}: role={info['selection_role']} eligible={info['is_eligible']}", info["hyperparams"])
        assert (len(rows), rows["target_week"].max()) == (17 * 50, date(2011, 12, 5))
        known = rows.merge(sales, on=["sku", "target_week"])
        validation = known["target_week"] <= date(2011, 10, 3)
        for name, part in (("validation", known[validation]), ("test", known[~validation])):
            stored = info["metrics"][name]
            error, total = part["units"] - part["sold_units"], part["sold_units"].sum()
            assert len(part) == 400
            assert (stored["mae"], stored["wape"], stored["bias"]) == pytest.approx(
                (error.abs().mean(), error.abs().sum() / total, error.sum() / total), abs=0.006)
            by_product = product_wape(part)
            quartiles = by_product.quantile([0, .25, .5, .75, 1]).round(3).tolist()
            worst = by_product.tail(5)[::-1].round(3).to_dict()
            print(f"  {name}: {stored}\n    품목별 WAPE 사분위 {quartiles}, 최악 {worst}")
        for config, metrics in sorted(info["metrics"].get("search", {}).items(), key=lambda item: item[1]["wape"]):
            print(f"    {config:28} WAPE {metrics['wape']:.4f} Bias {metrics['bias']:+.4f} 보정 {metrics['clipped']}")
        print("  다음 주 합계", round(rows[rows["target_week"] == date(2011, 12, 5)]["units"].sum()))


def test_reload_adds_nothing_and_other_files_are_rejected(loaded):
    conn, parsed, _, _ = loaded
    assert store_sales(conn, parsed, new_job(conn)).inserted_rows == 0
    with pytest.raises(ImportRejected, match="DATASET_ALREADY_LOADED"):
        store_sales(conn, replace(parsed, sha256="0" * 64), new_job(conn))
    assert conn.scalar(text("SELECT count(*) FROM sales_lines")) == 536_429
