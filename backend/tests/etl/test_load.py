import pandas as pd
import pytest
from sqlalchemy import text

from app.etl.load import ImportRejected, parse_file, store_sales
from app.etl.weekly import rebuild_weekly
from tests.etl.factory import HEADER, write_xlsx

ITEMS = [
    ("536365", "85123a", 6, "2010-12-01 08:26", 2.55),
    ("536366", 22384, 10, "2010-12-06 09:00", 1.65),
    ("536367", 22384, 100, "2010-12-07 09:00", 1.65),
    ("C536368", 22384, -100, "2010-12-07 10:00", 1.65),
    ("C536369", 22384, -5, "2010-12-08 10:00", 1.65),
    ("C536370", "POST", -1, "2010-12-08 11:00", 18.0),
    ("536371", 22384, 1, "2010-12-08 12:00", 0.0),
    ("536372", 22384, 4, "2010-12-19 12:00", 1.65),
]


def new_job(conn):
    # 한 번에 1건만 대기·실행할 수 있으므로 끝난 상태로 만든다.
    sql = "INSERT INTO import_runs (file_name, status) VALUES ('t.xlsx', 'SUCCEEDED') RETURNING job_id"
    return conn.scalar(text(sql))


def lines(conn):
    return conn.scalar(text("SELECT count(*) FROM sales_lines"))


def test_store_keeps_only_the_four_types(conn, tmp_path):
    parsed = parse_file(write_xlsx(tmp_path / "a.xlsx", *ITEMS))
    job = new_job(conn)
    result = store_sales(conn, parsed, job)
    found = conn.execute(text("SELECT sku, quantity, transaction_type FROM sales_lines ORDER BY source_row_key")).all()
    assert [tuple(row) for row in found] == [
        ("85123A", 6, "SALE"),  # 대문자로 통일
        ("22384", 10, "SALE"),
        ("22384", 100, "REVERSED_SALE"),
        ("22384", -100, "REVERSED_RETURN"),
        ("22384", -5, "RETURN"),
        ("22384", 4, "SALE"),
    ]
    assert (result.source_rows, result.accepted_rows, result.inserted_rows, result.rejected_rows) == (8, 6, 6, 2)
    assert result.rejected_by_reason == {"NON_POSITIVE_PRICE": 1, "NON_PRODUCT_CANCELLATION": 1}
    saved = conn.execute(text("SELECT dataset_hash, source_rows, accepted_rows, rejected_rows, rejected_by_reason "
                              "FROM import_runs WHERE job_id = :id"), {"id": job}).one()
    assert tuple(saved) == (parsed.sha256, 8, 6, 2, result.rejected_by_reason)


def test_same_file_twice_adds_nothing(conn, tmp_path):
    parsed = parse_file(write_xlsx(tmp_path / "a.xlsx", *ITEMS))
    store_sales(conn, parsed, new_job(conn))
    rebuild_weekly(conn)
    before = conn.execute(text("SELECT * FROM weekly_sales ORDER BY 1, 2")).all()
    assert store_sales(conn, parsed, new_job(conn)).inserted_rows == 0
    rebuild_weekly(conn)
    assert lines(conn) == 6
    assert conn.execute(text("SELECT * FROM weekly_sales ORDER BY 1, 2")).all() == before


def test_a_different_file_is_rejected_and_data_stays(conn, tmp_path):
    store_sales(conn, parse_file(write_xlsx(tmp_path / "a.xlsx", *ITEMS)), new_job(conn))
    changed = [("536365", "85123a", 7, "2010-12-01 08:26", 2.55), *ITEMS[1:]]
    other = parse_file(write_xlsx(tmp_path / "b.xlsx", *changed))
    with pytest.raises(ImportRejected) as error:
        store_sales(conn, other, new_job(conn))
    assert error.value.code == "DATASET_ALREADY_LOADED"
    assert lines(conn) == 6
    assert conn.scalar(text("SELECT quantity FROM sales_lines WHERE sku = '85123A'")) == 6


def test_customer_id_is_never_read(tmp_path):
    parsed = parse_file(write_xlsx(tmp_path / "a.xlsx", *ITEMS))
    assert not [column for column in parsed.rows.columns if "customer" in column.lower()]


@pytest.mark.parametrize("column,value", [("Quantity", "many"), ("UnitPrice", None), ("InvoiceDate", "soon")])
def test_bad_values_are_rejected(tmp_path, column, value):
    path = write_xlsx(tmp_path / "a.xlsx", *ITEMS)
    df = pd.read_excel(path).astype({column: object})
    df.loc[2, column] = value
    df.to_excel(path, index=False)
    with pytest.raises(ImportRejected) as error:
        parse_file(path)
    assert error.value.code == "INVALID_FILE"
    assert column in error.value.detail


def test_missing_column_and_non_excel_are_rejected(tmp_path):
    pd.DataFrame(columns=[name for name in HEADER if name != "Quantity"]).to_excel(tmp_path / "a.xlsx", index=False)
    (tmp_path / "b.xlsx").write_text("not a workbook")
    for name in ("a.xlsx", "b.xlsx"):
        with pytest.raises(ImportRejected) as error:
            parse_file(tmp_path / name)
        assert error.value.code == "INVALID_FILE"
