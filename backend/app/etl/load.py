"""원본 XLSX를 읽어 거래 테이블에 넣는다."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from sqlalchemy import Connection, text

from app.etl.classify import classify

# 원본 열 이름 → 내부 이름. CustomerID는 읽지 않는다.
COLUMNS = {
    "InvoiceNo": "invoice_no",
    "StockCode": "sku",
    "Description": "description",
    "Quantity": "quantity",
    "InvoiceDate": "occurred_at",
    "UnitPrice": "unit_price",
    "Country": "country",
}
TRANSACTION_TYPES = {
    "SALE": "SALE",
    "REVERSED_SALE": "REVERSED_SALE",
    "CANCELLATION": "RETURN",
    "REVERSED_CANCELLATION": "REVERSED_RETURN",
}


class ImportRejected(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class ParsedFile:
    sha256: str
    rows: pd.DataFrame


@dataclass(frozen=True)
class ImportResult:
    source_rows: int
    accepted_rows: int
    inserted_rows: int  # 이미 있던 행은 세지 않는다
    rejected_rows: int
    rejected_by_reason: dict[str, int]


def parse_file(path: Path) -> ParsedFile:
    """읽고 분류만 한다. DB에는 쓰지 않는다."""
    with path.open("rb") as file:
        sha256 = hashlib.file_digest(file, "sha256").hexdigest()
    try:
        raw = pd.read_excel(path, usecols=list(COLUMNS), dtype={"InvoiceNo": str, "StockCode": str}, engine="openpyxl")
    except Exception as error:  # 엑셀이 아니거나 열이 없는 파일은 라이브러리마다 예외가 다르다
        raise ImportRejected("INVALID_FILE", f"읽을 수 없는 파일: {type(error).__name__}") from error

    rows = raw.rename(columns=COLUMNS)
    rows["quantity"] = _numbers(raw, "Quantity", whole=True).astype("int64")
    rows["unit_price"] = _numbers(raw, "UnitPrice")
    rows["occurred_at"] = _complete(raw, "InvoiceDate", pd.to_datetime(raw["InvoiceDate"], errors="coerce"))
    for source in ("InvoiceNo", "StockCode", "Country"):
        rows[COLUMNS[source]] = _complete(raw, source, raw[source]).astype(str).str.strip()
    rows["sku"] = rows["sku"].str.upper()  # 같은 상품이 대소문자만 다르게 기록돼 있다
    rows["description"] = rows["description"].astype("string").str.strip()
    rows["row_no"] = rows.index + 2  # 엑셀 행 번호. 1행은 제목이다
    return ParsedFile(sha256, classify(rows))


def _complete(raw: pd.DataFrame, column: str, values: pd.Series) -> pd.Series:
    if values.isna().any():
        first = values.isna().idxmax() + 2
        raise ImportRejected("INVALID_FILE", f"{column} 열의 {first}행을 읽을 수 없음(모두 {values.isna().sum()}건)")
    return values


def _numbers(raw: pd.DataFrame, column: str, whole: bool = False) -> pd.Series:
    values = pd.to_numeric(raw[column], errors="coerce").astype("float64")
    if whole:
        values = values.where(values % 1 == 0)
    return _complete(raw, column, values)


def store_sales(conn: Connection, parsed: ParsedFile, job_id: int) -> ImportResult:
    """거래행과 상품을 저장하고 적재 건수를 기록한다. 커밋은 호출한 쪽이 한다."""
    loaded = conn.scalar(text("SELECT split_part(source_row_key, ':', 1) FROM sales_lines LIMIT 1"))
    if loaded not in (None, parsed.sha256):
        raise ImportRejected("DATASET_ALREADY_LOADED")

    rows = parsed.rows
    accepted = rows[rows["category"].isin(TRANSACTION_TYPES)]
    rejected = rows.loc[~rows["category"].isin(TRANSACTION_TYPES), "category"].value_counts().sort_index()

    _store_products(conn, accepted)
    inserted = _store_lines(conn, accepted, parsed.sha256, job_id)
    result = ImportResult(
        source_rows=len(rows),
        accepted_rows=len(accepted),
        inserted_rows=inserted,
        rejected_rows=len(rows) - len(accepted),
        rejected_by_reason={reason: int(count) for reason, count in rejected.items()},
    )
    conn.execute(
        text("""UPDATE import_runs SET dataset_hash = :hash, source_rows = :source, accepted_rows = :accepted,
                rejected_rows = :rejected, rejected_by_reason = CAST(:reasons AS jsonb) WHERE job_id = :job"""),
        {
            "hash": parsed.sha256,
            "source": result.source_rows,
            "accepted": result.accepted_rows,
            "rejected": result.rejected_rows,
            "reasons": json.dumps(result.rejected_by_reason),
            "job": job_id,
        },
    )
    return result


def _store_products(conn: Connection, accepted: pd.DataFrame) -> None:
    """상품명이 여러 개면 가장 자주 쓰인 이름, 횟수가 같으면 가나다순으로 앞선 이름을 쓴다."""
    names = accepted.groupby(["sku", "description"]).size().reset_index(name="uses")
    names = names.sort_values(["sku", "uses", "description"], ascending=[True, False, True]).drop_duplicates("sku")
    by_sku = dict(zip(names["sku"], names["description"], strict=True))
    products = [{"sku": sku, "name": by_sku.get(sku, sku)} for sku in sorted(accepted["sku"].unique())]
    if products:
        conn.execute(text("INSERT INTO products (sku, name) VALUES (:sku, :name) ON CONFLICT DO NOTHING"), products)


def _store_lines(conn: Connection, accepted: pd.DataFrame, sha256: str, job_id: int) -> int:
    conn.execute(text("CREATE TEMP TABLE incoming (LIKE sales_lines) ON COMMIT DROP"))
    columns = ["row_no", "invoice_no", "sku", "occurred_at", "quantity", "unit_price", "country", "category"]
    with conn.connection.cursor() as cursor, cursor.copy("COPY incoming FROM STDIN") as copy:
        for row_no, invoice, sku, at, quantity, price, country, category in accepted[columns].itertuples(
            index=False, name=None
        ):
            key = f"{sha256}:{row_no}"
            copy.write_row((key, job_id, invoice, sku, at, quantity, price, country, TRANSACTION_TYPES[category]))
    inserted = conn.execute(
        text("INSERT INTO sales_lines SELECT * FROM incoming ON CONFLICT (source_row_key) DO NOTHING")
    ).rowcount
    conn.execute(text("DROP TABLE incoming"))
    return inserted
