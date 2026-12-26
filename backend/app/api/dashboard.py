from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import Engine, text

from app.api.errors import ApiError
from app.auth import require_user
from app.db import app_engine
from app.etl.weekly import anchor_date

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"], dependencies=[Depends(require_user)])

SUMS = """coalesce(sum(sold_units), 0) AS sold_units, coalesce(sum(gross_sales_gbp), 0) AS gross_sales_gbp,
          coalesce(sum(return_units), 0) AS return_units"""
IN_PERIOD = "week_start BETWEEN :start AND :end"


class Weeks(BaseModel):
    """양 끝을 포함하는 주 시작일(월요일)."""

    start_week: date
    end_week: date


class Totals(BaseModel):
    sold_units: int
    gross_sales_gbp: float
    return_units: int


class WeekTotals(Totals):
    week_start: date


class ThisWeek(WeekTotals):
    previous_units: int
    change_pct: float | None  # 지난주 판매량이 0이면 계산할 수 없다


class ProductSales(BaseModel):
    sku: str
    product_name: str
    sold_units: int
    gross_sales_gbp: float


class ProductChange(BaseModel):
    sku: str
    product_name: str
    sold_units: int
    previous_units: int
    change_units: int
    change_pct: float | None


class Dashboard(BaseModel):
    anchor_date: date
    currency: str = "GBP"
    product_count: int
    available_weeks: Weeks
    period: Weeks
    totals: Totals
    this_week: ThisWeek  # 조회 기간과 관계없이 기준일이 속한 주
    weekly: list[WeekTotals]
    top_products: list[ProductSales]
    changes: list[ProductChange]


def change_pct(now: int, before: int) -> float | None:
    return round((now - before) / before * 100, 1) if before else None


def _period(available: Weeks, start: date | None, end: date | None) -> Weeks:
    period = Weeks(start_week=start or available.start_week, end_week=end or available.end_week)
    if period.start_week.weekday() or period.end_week.weekday():
        raise ApiError(422, "INVALID_REQUEST", "기간은 주 시작일(월요일)로 지정하세요.")
    if not available.start_week <= period.start_week <= period.end_week <= available.end_week:
        raise ApiError(422, "INVALID_REQUEST",
                       f"기간은 {available.start_week}부터 {available.end_week} 사이여야 합니다.")
    return period


@router.get("")
def get_dashboard(
    engine: Annotated[Engine, Depends(app_engine)], start_week: date | None = None, end_week: date | None = None
) -> Dashboard:
    """기간을 지정하지 않으면 전체 기간을 집계한다."""
    with engine.connect() as conn:
        anchor = anchor_date(conn)
        if anchor is None:
            raise ApiError(404, "NO_SALES_DATA", "적재한 판매 데이터가 없습니다.")
        first, count = conn.execute(text("SELECT min(week_start), count(DISTINCT sku) FROM weekly_sales")).one()
        this_week = anchor - timedelta(days=6)
        available = Weeks(start_week=first, end_week=this_week)
        period = _period(available, start_week, end_week)

        bounds = {"start": period.start_week, "end": period.end_week}
        totals = conn.execute(text(f"SELECT {SUMS} FROM weekly_sales WHERE {IN_PERIOD}"), bounds).mappings().one()
        weekly = conn.execute(text(f"SELECT week_start, {SUMS} FROM weekly_sales WHERE {IN_PERIOD} "
                                   "GROUP BY week_start ORDER BY week_start"), bounds).mappings().all()
        top = conn.execute(text(f"SELECT sku, name AS product_name, {SUMS} FROM weekly_sales JOIN products USING (sku) "
                                f"WHERE {IN_PERIOD} GROUP BY sku, name ORDER BY sum(sold_units) DESC, sku LIMIT 10"),
                           bounds).mappings().all()
        now = conn.execute(text(f"SELECT {SUMS} FROM weekly_sales WHERE week_start = :week"),
                           {"week": this_week}).mappings().one()
        changes = conn.execute(text("""
            SELECT sku, name AS product_name,
                   coalesce(sum(sold_units) FILTER (WHERE week_start = :week), 0) AS sold_units,
                   coalesce(sum(sold_units) FILTER (WHERE week_start = :week - 7), 0) AS previous_units
            FROM weekly_sales JOIN products USING (sku) WHERE week_start >= CAST(:week AS date) - 7
            GROUP BY sku, name"""), {"week": this_week}).mappings().all()

    products = [ProductChange(**row, change_units=row["sold_units"] - row["previous_units"],
                              change_pct=change_pct(row["sold_units"], row["previous_units"])) for row in changes]
    previous = sum(product.previous_units for product in products)
    return Dashboard(
        anchor_date=anchor,
        product_count=count,
        available_weeks=available,
        period=period,
        totals=Totals(**totals),
        this_week=ThisWeek(week_start=this_week, **now, previous_units=previous,
                           change_pct=change_pct(now["sold_units"], previous)),
        weekly=[WeekTotals(**row) for row in weekly],
        top_products=[ProductSales(**row) for row in top],
        changes=sorted(products, key=lambda product: (-product.change_units, product.sku)),
    )
