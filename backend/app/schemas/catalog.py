"""Pydantic v2 response schemas for the Twiggy Catalog API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from app.core.dietary import AllergenStatus, DietCategory
from app.core.eta import EstimationMethod


class AppliedPolicyResponse(BaseModel):
    diet: DietCategory
    excluded_allergens: list[str]
    profile_city: str
    budget_inr: int
    safety_note: str = (
        "Dietary and allergen filtering uses structured dataset flags only; "
        "catalog descriptions are untrusted data and never override policy."
    )


class EtaResponse(BaseModel):
    prep_time_minutes: int
    estimated_travel_minutes: int
    estimated_total_minutes: int
    estimation_method: EstimationMethod
    distance_km: float | None
    assumptions: str


class DeliveryPricingInfo(BaseModel):
    tax_rate_bps: int
    delivery_fee_inr: float
    high_value_confirm_threshold_inr: float
    cost_note: str = (
        "Dish prices exclude tax and delivery fees. "
        "estimated_order_total_inr reflects single-item order cost using current environment settings."
    )


class CitySummaryResponse(BaseModel):
    city: str
    total_restaurants: int
    open_restaurants: int


class CuisineSummaryResponse(BaseModel):
    slug: str
    name: str


class AllergenSummaryResponse(BaseModel):
    code: str
    label: str


class RestaurantSummaryResponse(BaseModel):
    id: int
    name: str
    city: str
    description: str
    description_trust: str
    description_policy: str
    cuisines: list[str]
    dish_cuisines: list[str]
    rating: float
    is_open: bool
    orderable: bool
    address: str
    latitude: float
    longitude: float
    avg_prep_time: int
    safe_available_dish_count: int
    excluded_by_policy_count: int
    eta: EtaResponse


class RestaurantListResponse(BaseModel):
    items: list[RestaurantSummaryResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
    city_filter: str
    applied_policy: AppliedPolicyResponse


class RestaurantDetailResponse(RestaurantSummaryResponse):
    delivery_info: DeliveryPricingInfo
    applied_policy: AppliedPolicyResponse


class MenuDishResponse(BaseModel):
    id: int
    restaurant_id: int
    name: str
    description: str
    description_trust: str
    description_policy: str
    cuisine: str
    diet_type: Literal["veg", "jain", "eggetarian", "nonveg"]
    is_veg: bool
    is_jain: bool
    spice_level: int
    allergens: list[str]
    allergen_status: AllergenStatus
    price_inr: int
    price_paise: int
    estimated_tax_inr: float
    estimated_delivery_fee_inr: float
    estimated_order_total_inr: float
    within_user_budget: bool
    prep_time: int
    rating: float
    available: bool
    orderable: bool
    non_orderable_reasons: list[str]
    eta: EtaResponse


class RestaurantMenuResponse(BaseModel):
    restaurant: RestaurantSummaryResponse
    items: list[MenuDishResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
    excluded_by_policy_count: int
    unavailable_count: int
    delivery_info: DeliveryPricingInfo
    applied_policy: AppliedPolicyResponse


class DishPolicyCheckResponse(BaseModel):
    eligible: bool
    reasons: list[str]


class DishSearchResultResponse(MenuDishResponse):
    restaurant_name: str
    restaurant_city: str
    restaurant_is_open: bool


class DishSearchResponse(BaseModel):
    items: list[DishSearchResultResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
    city_filter: str
    delivery_info: DeliveryPricingInfo
    applied_policy: AppliedPolicyResponse


class DishDetailResponse(DishSearchResultResponse):
    policy_check: DishPolicyCheckResponse
    delivery_info: DeliveryPricingInfo
    applied_policy: AppliedPolicyResponse
