"""Pydantic v2 schemas for order preview, two-tier confirmations, and order placement."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.catalog import AppliedPolicyResponse, EtaResponse


class OrderPreviewItemResponse(BaseModel):
    dish_id: int
    dish_name: str
    diet_type: str
    quantity: int
    unit_price_paise: int
    line_total_paise: int
    unit_price_inr: Decimal
    line_total_inr: Decimal


class ConfirmationResponse(BaseModel):
    confirmation_id: str
    status: str
    cart_id: str
    cart_version: int
    restaurant_id: int
    restaurant_name: str
    profile_fingerprint: str
    snapshot_hash: str
    items: list[OrderPreviewItemResponse]
    subtotal_paise: int
    tax_paise: int
    delivery_fee_paise: int
    total_paise: int
    subtotal_inr: Decimal
    tax_inr: Decimal
    delivery_fee_inr: Decimal
    total_inr: Decimal
    within_user_budget: bool
    requires_high_value_confirm: bool
    high_value_threshold_inr: Decimal
    primary_confirmed_at: datetime | None
    high_value_confirmed_at: datetime | None
    expires_at: datetime
    required_steps: list[str]
    eta: EtaResponse
    applied_policy: AppliedPolicyResponse


class PrimaryConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    explicit_confirm: bool


class HighValueConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    high_value_confirm: bool
    acknowledged_total_inr: Decimal = Field(gt=0)


class PlaceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    confirmation_id: uuid.UUID
    idempotency_key: str = Field(min_length=1, max_length=64)
    delivery_address: str | None = Field(default=None, max_length=255)

    @field_validator("idempotency_key")
    @classmethod
    def _clean_key(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("idempotency_key must be non-empty.")
        return cleaned

    @field_validator("delivery_address")
    @classmethod
    def _clean_address(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.strip().split())
        return cleaned or None


class OrderItemResponse(BaseModel):
    dish_id: int
    dish_name: str
    diet_type: str
    unit_price_paise: int
    quantity: int
    line_total_paise: int
    unit_price_inr: Decimal
    line_total_inr: Decimal


class OrderResponse(BaseModel):
    id: str
    order_number: str
    restaurant_id: int
    restaurant_name: str
    confirmation_id: str
    status: Literal["placed", "preparing", "out_for_delivery", "delivered", "cancelled"]
    items: list[OrderItemResponse]
    subtotal_paise: int
    tax_paise: int
    delivery_fee_paise: int
    total_paise: int
    subtotal_inr: Decimal
    tax_inr: Decimal
    delivery_fee_inr: Decimal
    total_inr: Decimal
    delivery_address: str
    eta: EtaResponse
    placed_at: datetime


class OrderListResponse(BaseModel):
    items: list[OrderResponse]
    total: int
    page: int
    page_size: int
