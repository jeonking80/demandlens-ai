from decimal import Decimal

import pytest
from sqlalchemy import text

from app.replenishment import rebuild_inventory, suggest_units


@pytest.mark.parametrize("pred,safety,avail,inbound,want", [
    ("120", 20, 70, 30, 40),    # 기획서 예시
    ("120.2", 20, 70, 30, 41),  # 올림
    ("10", 0, 50, 0, 0),        # 재고 충분
    ("10.01", 0, 10, 0, 1),
    ("0", 0, 0, 0, 0),
])
def test_suggest_units(pred, safety, avail, inbound, want):
    assert suggest_units(Decimal(pred), safety, avail, inbound) == want


def test_virtual_inventory_is_the_same_every_time(conn):
    conn.execute(text("INSERT INTO products (sku, name, active) SELECT 's' || n, 'P', n <= 50 "
                      "FROM generate_series(1, 60) n"))
    conn.execute(text("INSERT INTO weekly_sales SELECT 's' || n, date '2011-11-28' - 7 * w, n * 10, 1, 0 "
                      "FROM generate_series(1, 50) n, generate_series(0, 5) w"))
    sql = text("SELECT * FROM inventory_scenarios ORDER BY sku")
    rebuild_inventory(conn)
    first = conn.execute(sql).mappings().all()
    rebuild_inventory(conn)
    assert conn.execute(sql).mappings().all() == first
    assert len(first) == 50
    assert {str(row["snapshot_date"]) for row in first} == {"2011-12-04"}
    # 시연에서 발주가 필요한 품목과 필요 없는 품목이 모두 나와야 한다.
    needed = [suggest_units(Decimal(int(row["sku"][1:]) * 10), row["safety_stock"], row["available_units"],
                            row["inbound_units"]) > 0 for row in first]
    assert 10 <= sum(needed) <= 40
