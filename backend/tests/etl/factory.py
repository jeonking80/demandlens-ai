from pathlib import Path

import pandas as pd

HEADER = ["InvoiceNo", "StockCode", "Description", "Quantity", "InvoiceDate", "UnitPrice", "CustomerID", "Country"]


def write_xlsx(path: Path, *items) -> Path:
    """(전표, 상품코드, 수량, 일시, 단가) 목록으로 원본과 같은 형식의 파일을 만든다."""
    records = [
        (invoice, sku, f"ITEM {str(sku).strip().upper()}", quantity, pd.Timestamp(at), price, 17850, "United Kingdom")
        for invoice, sku, quantity, at, price in items
    ]
    pd.DataFrame(records, columns=HEADER).to_excel(path, index=False)
    return path
