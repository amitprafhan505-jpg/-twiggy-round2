"""Authenticated, policy-enforced catalog discovery endpoints."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import User
from app.db.session import get_db
from app.routers.deps import get_app_settings, get_current_user
from app.schemas.catalog import (
    AllergenSummaryResponse,
    CitySummaryResponse,
    CuisineSummaryResponse,
    DishDetailResponse,
    DishSearchResponse,
    RestaurantDetailResponse,
    RestaurantListResponse,
    RestaurantMenuResponse,
)
from app.services import catalog_service

router = APIRouter(prefix="/api", tags=["catalog"])


@router.get("/cities", response_model=list[CitySummaryResponse])
def get_cities(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CitySummaryResponse]:
    return catalog_service.list_cities(db)


@router.get("/cuisines", response_model=list[CuisineSummaryResponse])
def get_cuisines(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CuisineSummaryResponse]:
    return catalog_service.list_cuisines(db)


@router.get("/allergens", response_model=list[AllergenSummaryResponse])
def get_allergens(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AllergenSummaryResponse]:
    return catalog_service.list_allergens(db)


@router.get("/restaurants", response_model=RestaurantListResponse)
def list_restaurants(
    city: str | None = Query(default=None, max_length=80),
    cuisine: str | None = Query(default=None, max_length=64),
    q: str | None = Query(default=None, max_length=120),
    include_closed: bool = Query(default=False),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    max_prep_time: int | None = Query(default=None, ge=1, le=240),
    max_dish_price: int | None = Query(default=None, ge=1, le=100_000),
    only_with_safe_dishes: bool = Query(default=True),
    veg_only: bool = Query(default=False),
    jain_only: bool = Query(default=False),
    exclude_allergens: str | None = Query(default=None, max_length=255),
    user_lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    user_lon: float | None = Query(default=None, ge=-180.0, le=180.0),
    sort: Literal["rating", "prep_time", "eta", "name"] = Query(default="rating"),
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RestaurantListResponse:
    """Search restaurants applying the authenticated user's DB dietary and allergen policy."""
    return catalog_service.search_restaurants(
        db,
        current_user,
        city=city,
        cuisine=cuisine,
        q=q,
        include_closed=include_closed,
        min_rating=min_rating,
        max_prep_time=max_prep_time,
        max_dish_price=max_dish_price,
        only_with_safe_dishes=only_with_safe_dishes,
        veg_only=veg_only,
        jain_only=jain_only,
        exclude_allergens=exclude_allergens,
        user_lat=user_lat,
        user_lon=user_lon,
        sort=sort,
        page=page,
        page_size=page_size,
    )


@router.get("/restaurants/{restaurant_id}", response_model=RestaurantDetailResponse)
def get_restaurant(
    restaurant_id: int = Path(ge=1),
    user_lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    user_lon: float | None = Query(default=None, ge=-180.0, le=180.0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> RestaurantDetailResponse:
    return catalog_service.get_restaurant_detail(
        db,
        current_user,
        restaurant_id,
        settings,
        user_lat=user_lat,
        user_lon=user_lon,
    )


@router.get("/restaurants/{restaurant_id}/menu", response_model=RestaurantMenuResponse)
def get_restaurant_menu(
    restaurant_id: int = Path(ge=1),
    cuisine: str | None = Query(default=None, max_length=64),
    q: str | None = Query(default=None, max_length=120),
    max_price: int | None = Query(default=None, ge=1, le=100_000),
    max_spice: int | None = Query(default=None, ge=1, le=5),
    include_unavailable: bool = Query(default=False),
    within_budget_only: bool = Query(default=False),
    veg_only: bool = Query(default=False),
    jain_only: bool = Query(default=False),
    exclude_allergens: str | None = Query(default=None, max_length=255),
    user_lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    user_lon: float | None = Query(default=None, ge=-180.0, le=180.0),
    sort: Literal["rating", "price_asc", "price_desc", "prep_time", "name"] = Query(default="rating"),
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=25, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> RestaurantMenuResponse:
    """Retrieve a restaurant's menu filtered strictly by the authenticated user's profile."""
    return catalog_service.get_restaurant_menu(
        db,
        current_user,
        restaurant_id,
        settings,
        cuisine=cuisine,
        q=q,
        max_price=max_price,
        max_spice=max_spice,
        include_unavailable=include_unavailable,
        within_budget_only=within_budget_only,
        veg_only=veg_only,
        jain_only=jain_only,
        exclude_allergens=exclude_allergens,
        user_lat=user_lat,
        user_lon=user_lon,
        sort=sort,
        page=page,
        page_size=page_size,
    )


@router.get("/dishes/search", response_model=DishSearchResponse)
def search_dishes(
    q: str | None = Query(default=None, max_length=120),
    city: str | None = Query(default=None, max_length=80),
    cuisine: str | None = Query(default=None, max_length=64),
    max_price: int | None = Query(default=None, ge=1, le=100_000),
    max_spice: int | None = Query(default=None, ge=1, le=5),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    max_prep_time: int | None = Query(default=None, ge=1, le=240),
    restaurant_id: int | None = Query(default=None, ge=1),
    within_budget_only: bool = Query(default=True),
    veg_only: bool = Query(default=False),
    jain_only: bool = Query(default=False),
    exclude_allergens: str | None = Query(default=None, max_length=255),
    user_lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    user_lon: float | None = Query(default=None, ge=-180.0, le=180.0),
    sort: Literal["rating", "price_asc", "price_desc", "prep_time", "name"] = Query(default="rating"),
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=25, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> DishSearchResponse:
    """Search orderable dishes across open restaurants, strictly filtered by the user's DB profile."""
    return catalog_service.search_dishes(
        db,
        current_user,
        settings,
        q=q,
        city=city,
        cuisine=cuisine,
        max_price=max_price,
        max_spice=max_spice,
        min_rating=min_rating,
        max_prep_time=max_prep_time,
        restaurant_id=restaurant_id,
        within_budget_only=within_budget_only,
        veg_only=veg_only,
        jain_only=jain_only,
        exclude_allergens=exclude_allergens,
        user_lat=user_lat,
        user_lon=user_lon,
        sort=sort,
        page=page,
        page_size=page_size,
    )


@router.get("/dishes/{dish_id}", response_model=DishDetailResponse)
def get_dish(
    dish_id: int = Path(ge=1),
    user_lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    user_lon: float | None = Query(default=None, ge=-180.0, le=180.0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> DishDetailResponse:
    return catalog_service.get_dish_detail(db, current_user, dish_id, settings, user_lat=user_lat, user_lon=user_lon)
