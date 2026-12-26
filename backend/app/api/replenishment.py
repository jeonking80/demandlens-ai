from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine, text

from app.api.errors import ApiError
from app.api.products import find_product
from app.auth import require_user
from app.db import app_engine
from app.replenishment import suggest_units

router = APIRouter(prefix="/api/replenishment", tags=["replenishment"], dependencies=[Depends(require_user)])

Units = Annotated[int, Field(strict=True, ge=0, le=10_000_000)]


class PreviewRequest(BaseModel):
    # 예측값을 함께 보내면 무시하지 않고 거절한다. 예측은 서버가 활성 모델에서만 읽는다.
    model_config = ConfigDict(extra="forbid")

    sku: str
    available_units: Units
    inbound_units: Units
    safety_stock: Units


class Preview(BaseModel):
    review_id: int
    sku: str
    product_name: str
    run_id: int
    anchor_date: date
    target_week: date
    predicted_units: float
    available_units: int
    inbound_units: int
    safety_stock: int
    suggested_order_units: int
    is_virtual: Literal[True] = True


@router.post("/preview")
def preview(body: PreviewRequest, engine: Annotated[Engine, Depends(app_engine)]) -> Preview:
    """발주 검토 수량을 계산하고 사용한 모델과 함께 기록한다. 실제 발주는 하지 않는다."""
    with engine.begin() as conn:
        product = find_product(conn, body.sku)
        forecast = conn.execute(text("SELECT run_id, anchor_date, target_week, predicted_units "
                                     "FROM analytics.forecast_next_week WHERE sku = :sku"),
                                {"sku": body.sku}).mappings().one_or_none()
        if forecast is None:
            raise ApiError(409, "NO_ACTIVE_MODEL", "채택한 모델이 없어 발주 검토를 보류합니다.")
        suggested = suggest_units(forecast["predicted_units"], body.safety_stock, body.available_units,
                                  body.inbound_units)
        values = {**body.model_dump(), **forecast, "suggested_order_units": suggested}
        review_id = conn.scalar(text("""
            INSERT INTO replenishment_reviews (sku, forecast_run_id, anchor_date, predicted_units, available_units,
                                               inbound_units, safety_stock, suggested_order_units)
            VALUES (:sku, :run_id, :anchor_date, :predicted_units, :available_units,
                    :inbound_units, :safety_stock, :suggested_order_units) RETURNING review_id"""), values)
    return Preview(review_id=review_id, product_name=product.product_name, **values)
