"""Authenticated confirmation and order lifecycle endpoints (Phase 4)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Path, Query, Response, status
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import User
from app.db.session import get_db
from app.routers.deps import get_app_settings, get_current_user
from app.schemas.orders import (
    ConfirmationResponse,
    HighValueConfirmRequest,
    OrderListResponse,
    OrderResponse,
    PlaceOrderRequest,
    PrimaryConfirmRequest,
)
from app.services import order_service

confirmations_router = APIRouter(prefix="/api/confirmations", tags=["confirmations"])
orders_router = APIRouter(prefix="/api/orders", tags=["orders"])


@confirmations_router.post("", response_model=ConfirmationResponse, status_code=status.HTTP_201_CREATED)
def create_confirmation(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> ConfirmationResponse:
    """Preview the current cart. This never places or confirms an order."""
    return order_service.preview_order(db, current_user, settings)


@confirmations_router.get("/{confirmation_id}", response_model=ConfirmationResponse)
def get_confirmation(
    confirmation_id: uuid.UUID = Path(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> ConfirmationResponse:
    return order_service.get_confirmation(db, current_user, confirmation_id, settings)


@confirmations_router.post("/{confirmation_id}/confirm", response_model=ConfirmationResponse)
def confirm_confirmation(
    payload: PrimaryConfirmRequest,
    confirmation_id: uuid.UUID = Path(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> ConfirmationResponse:
    return order_service.confirm_order(
        db,
        current_user,
        confirmation_id,
        explicit_confirm=payload.explicit_confirm,
        settings=settings,
    )


@confirmations_router.post("/{confirmation_id}/confirm-high-value", response_model=ConfirmationResponse)
def confirm_high_value(
    payload: HighValueConfirmRequest,
    confirmation_id: uuid.UUID = Path(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> ConfirmationResponse:
    return order_service.confirm_high_value_order(
        db,
        current_user,
        confirmation_id,
        high_value_confirm=payload.high_value_confirm,
        acknowledged_total_inr=payload.acknowledged_total_inr,
        settings=settings,
    )


@confirmations_router.post("/{confirmation_id}/cancel")
def cancel_confirmation(
    confirmation_id: uuid.UUID = Path(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    return order_service.cancel_confirmation(db, current_user, confirmation_id)


@orders_router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def place_order(
    payload: PlaceOrderRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> OrderResponse:
    """Place an order from an explicitly confirmed, single-use confirmation. Replays return 200."""
    order, created = order_service.place_order(
        db,
        current_user,
        settings,
        confirmation_id=payload.confirmation_id,
        idempotency_key=payload.idempotency_key,
        delivery_address=payload.delivery_address,
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return order


@orders_router.get("", response_model=OrderListResponse)
def list_orders(
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderListResponse:
    return order_service.list_orders(db, current_user, page=page, page_size=page_size)


@orders_router.get("/{order_id}", response_model=OrderResponse)
def get_order(
    order_id: uuid.UUID = Path(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    return order_service.get_order_detail(db, current_user, order_id)


@orders_router.post("/{order_id}/cancel", response_model=OrderResponse)
def cancel_order(
    order_id: uuid.UUID = Path(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    return order_service.cancel_order(db, current_user, order_id)
