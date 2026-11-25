from __future__ import annotations

from fastapi import APIRouter, Request

from app.domain.schemas import OrderOut
from app.services import order_service

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.get("", response_model=list[OrderOut])
def list_orders(request: Request) -> list[OrderOut]:
    return order_service.list_orders(request.app.state.session_factory)


@router.get("/{order_id}", response_model=OrderOut)
def get_order(order_id: int, request: Request) -> OrderOut:
    return order_service.get_order(request.app.state.session_factory, order_id)
