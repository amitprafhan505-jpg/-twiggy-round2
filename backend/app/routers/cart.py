"""Authenticated, user-isolated cart management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import User
from app.db.session import get_db
from app.routers.deps import get_app_settings, get_current_user
from app.schemas.cart import (
    CartClearResponse,
    CartItemAddRequest,
    CartItemUpdateRequest,
    CartResponse,
)
from app.services import cart_service

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartResponse)
def view_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> CartResponse:
    return cart_service.get_cart(db, current_user, settings)


@router.post("/items", response_model=CartResponse)
def add_cart_item(
    payload: CartItemAddRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> CartResponse:
    return cart_service.add_item_to_cart(
        db,
        current_user,
        settings,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        replace_cart_if_different_restaurant=payload.replace_cart_if_different_restaurant,
    )


@router.patch("/items/{dish_id}", response_model=CartResponse)
def update_cart_item(
    payload: CartItemUpdateRequest,
    dish_id: int = Path(gt=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> CartResponse:
    return cart_service.update_cart_item_quantity(
        db,
        current_user,
        settings,
        dish_id=dish_id,
        quantity=payload.quantity,
    )


@router.delete("/items/{dish_id}", response_model=CartResponse)
def delete_cart_item(
    dish_id: int = Path(gt=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> CartResponse:
    return cart_service.remove_cart_item(db, current_user, settings, dish_id=dish_id)


@router.delete("", response_model=CartClearResponse)
def clear_my_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartClearResponse:
    return cart_service.clear_cart(db, current_user)
