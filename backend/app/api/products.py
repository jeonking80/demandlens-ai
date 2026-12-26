from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import Connection, Engine, text

from app.api.errors import ApiError
from app.auth import require_user
from app.db import app_engine
from app.etl.weekly import anchor_date
from app.ml.metrics import Metrics
from app.replenishment import SCENARIO

router = APIRouter(prefix="/api/products", tags=["products"], dependencies=[Depends(require_user)])


class Product(BaseModel):
    sku: str
    product_name: str


class WeekSales(BaseModel):
    week_start: date
    sold_units: int
    gross_sales_gbp: float
    return_units: int


class Forecast(BaseModel):
    target_week: date
    predicted_units: float


class ComparedModel(BaseModel):
    run_id: int
    algorithm: str
    selection_role: Literal["ml_candidate", "baseline_candidate"] | None
    is_eligible: bool
    is_active: bool
    validation: Metrics
    test: Metrics


class ActiveModel(BaseModel):
    run_id: int
    algorithm: str
    target_week: date  # 예측 대상 주
    forecasts: list[Forecast]  # 검증·테스트 구간의 1주 앞 예측과 예측 대상 주
    comparison: list[ComparedModel]  # 같은 실험에서 비교한 모델


class Inventory(BaseModel):
    snapshot_date: date
    available_units: int
    inbound_units: int
    safety_stock: int
    is_virtual: Literal[True] = True


class ProductDetail(Product):
    anchor_date: date
    currency: str = "GBP"
    history: list[WeekSales]
    model: ActiveModel | None  # 채택한 모델이 없으면 null
    inventory: Inventory | None


def find_product(conn: Connection, sku: str) -> Product:
    """분석 대상 50개 품목만 찾는다."""
    name = conn.scalar(text("SELECT name FROM products WHERE sku = :sku AND active"), {"sku": sku})
    if name is None:
        raise ApiError(404, "PRODUCT_NOT_FOUND", "분석 대상 품목이 아닙니다.")
    return Product(sku=sku, product_name=name)


def _active_model(conn: Connection, sku: str) -> ActiveModel | None:
    # 한 문장으로 읽어, 그사이 모델이 바뀌어도 한 실험의 값만 보이게 한다.
    runs = conn.execute(text("""
        SELECT run_id, algorithm, selection_role, is_eligible, is_active,
               metrics -> 'validation' AS validation, metrics -> 'test' AS test
        FROM model_runs WHERE experiment_id = (SELECT experiment_id FROM model_runs WHERE is_active)
        ORDER BY run_id""")).mappings().all()
    if not runs:
        return None
    active = next(run for run in runs if run["is_active"])
    forecasts = conn.execute(text("SELECT target_week, predicted_units FROM forecasts "
                                  "WHERE run_id = :run_id AND sku = :sku ORDER BY target_week"),
                             {"run_id": active["run_id"], "sku": sku}).mappings().all()
    return ActiveModel(run_id=active["run_id"], algorithm=active["algorithm"],
                       target_week=forecasts[-1]["target_week"], forecasts=[Forecast(**row) for row in forecasts],
                       comparison=[ComparedModel(**run) for run in runs])


@router.get("")
def list_products(engine: Annotated[Engine, Depends(app_engine)]) -> list[Product]:
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT sku, name AS product_name FROM products WHERE active ORDER BY sku")).mappings()
        return [Product(**row) for row in rows]


@router.get("/{sku}")
def get_product(sku: str, engine: Annotated[Engine, Depends(app_engine)]) -> ProductDetail:
    with engine.connect() as conn:
        product = find_product(conn, sku)
        history = conn.execute(text("SELECT week_start, sold_units, gross_sales_gbp, return_units FROM weekly_sales "
                                    "WHERE sku = :sku ORDER BY week_start"), {"sku": sku}).mappings().all()
        inventory = conn.execute(text("SELECT snapshot_date, available_units, inbound_units, safety_stock "
                                      "FROM inventory_scenarios WHERE scenario_id = :scenario AND sku = :sku"),
                                 {"scenario": SCENARIO, "sku": sku}).mappings().one_or_none()
        return ProductDetail(**product.model_dump(), anchor_date=anchor_date(conn),
                             history=[WeekSales(**row) for row in history], model=_active_model(conn, sku),
                             inventory=Inventory(**inventory) if inventory else None)
