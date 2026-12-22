"""Pydantic v2 schemas for user-isolated cart management."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.catalog import AppliedPolicyResponse, EtaResponse


class CartItemAddRequest(BaseModel):
    """Add a dish to the authenticated user's cart. Client prices are ignored."""

    model_config = ConfigDict(extra="ignore")

    dish_id: int = Field(gt=0)
    quantity: int = Field(default=1, ge=1, le=50)
    replace_cart_if_different_restaurant: bool = False


class CartItemUpdateRequest(BaseModel):
    """Update quantity for a dish in the authenticated user's cart (0 removes item)."""

    model_config = ConfigDict(extra="ignore")

    quantity: int = Field(ge=0, le=50)


class CartItemResponse(BaseModel):
    dish_id: int
    dish_name: str
    diet_type: str
    is_veg: bool
    is_jain: bool
    allergens: list[str]
    quantity: int
    unit_price_paise: int
    line_total_paise: int
    unit_price_inr: Decimal
    line_total_inr: Decimal
    available: bool
    prep_time: int


class CartResponse(BaseModel):
    cart_id: str
    version: int
    restaurant_id: int | None
    restaurant_name: str | None
    restaurant_is_open: bool | None
    items: list[CartItemResponse]
    item_count: int
    subtotal_paise: int
    tax_paise: int
    delivery_fee_paise: int
    total_paise: int
    subtotal_inr: Decimal
    tax_inr: Decimal
    delivery_fee_inr: Decimal
    total_inr: Decimal
    within_user_budget: bool
    user_budget_inr: int
    requires_high_value_confirm: bool
    high_value_threshold_inr: Decimal
    eta: EtaResponse | None
    applied_policy: AppliedPolicyResponse


class CartClearResponse(BaseModel):
    cleared: bool
    cart_version: int
