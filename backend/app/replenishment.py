"""발주 검토 수량과 가상 재고. 재고·입고·안전재고는 원본에 없어 모두 가상으로 만든 값이다."""

import math
import random
from decimal import Decimal

from sqlalchemy import Connection, text

from app.etl.weekly import anchor_date

SCENARIO = "default"
SEED = 20111204


def suggest_units(predicted: Decimal, safety: int, available: int, inbound: int) -> int:
    return max(0, math.ceil(predicted + safety - available - inbound))


def rebuild_inventory(conn: Connection) -> None:
    """품목마다 최근 4주 평균 판매량에 비례하는 재고를 만든다. 같은 판매 데이터면 항상 같은 값이다."""
    recent = conn.execute(text("""
        SELECT sku, avg(sold_units)::float FROM weekly_sales
        WHERE week_start > (SELECT max(week_start) FROM weekly_sales) - 28
        GROUP BY sku ORDER BY sku COLLATE "C" """)).all()
    snapshot, rng = anchor_date(conn), random.Random(SEED)
    conn.execute(text("DELETE FROM inventory_scenarios WHERE scenario_id = :id"), {"id": SCENARIO})
    if not recent:
        return
    conn.execute(
        text("INSERT INTO inventory_scenarios VALUES (:scenario, :sku, :snapshot, :available, :inbound, :safety)"),
        [{"scenario": SCENARIO, "sku": sku, "snapshot": snapshot,
          "available": round(units * rng.uniform(0.2, 1.6)),
          "inbound": round(units * rng.choice([0, 0, 0.3, 0.6])),
          "safety": round(units * 0.2)} for sku, units in recent])
