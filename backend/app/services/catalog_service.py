"""Reusable policy-enforced catalog query service for API and future MCP/cart modules."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Collection

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.allergens import allergen_label, normalize_allergen_list
from app.core.dietary import (
    PolicyContext,
    build_dish_policy_sql_predicate,
    evaluate_dish_policy,
)
from app.core.errors import AppError
from app.core.eta import estimate_eta
from app.core.sanitization import (
    UNTRUSTED_TEXT_POLICY,
    UNTRUSTED_TRUST_LEVEL,
    sanitize_untrusted_text,
)
from app.db.models import (
    Allergen,
    Cuisine,
    Dish,
    DishAllergen,
    Restaurant,
    RestaurantCuisine,
    User,
    UserAllergen,
    UserProfile,
)
from app.schemas.catalog import (
    AllergenSummaryResponse,
    AppliedPolicyResponse,
    CitySummaryResponse,
    CuisineSummaryResponse,
    DeliveryPricingInfo,
    DishDetailResponse,
    DishPolicyCheckResponse,
    DishSearchResponse,
    DishSearchResultResponse,
    EtaResponse,
    MenuDishResponse,
    RestaurantDetailResponse,
    RestaurantListResponse,
    RestaurantMenuResponse,
    RestaurantSummaryResponse,
)


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _paise_to_inr(paise: int) -> float:
    return round(paise / 100.0, 2)


def _parse_extra_allergens(raw: str | None) -> list[str]:
    if not raw or not raw.strip():
        return []
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if len(parts) > 20:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="At most 20 allergens may be supplied in exclude_allergens.",
        )
    try:
        return normalize_allergen_list(parts)
    except ValueError as exc:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message=str(exc),
        ) from exc


def _validate_coords_pair(user_lat: float | None, user_lon: float | None) -> None:
    if (user_lat is None) != (user_lon is None):
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Both user_lat and user_lon must be provided together.",
        )


def _build_delivery_info(settings: Settings) -> DeliveryPricingInfo:
    return DeliveryPricingInfo(
        tax_rate_bps=settings.tax_rate_bps,
        delivery_fee_inr=_paise_to_inr(settings.delivery_fee_paise),
        high_value_confirm_threshold_inr=_paise_to_inr(settings.high_value_threshold_paise),
    )


def load_user_policy_context(
    session: Session,
    user: User,
    *,
    veg_only: bool = False,
    jain_only: bool = False,
    exclude_allergens_raw: str | None = None,
) -> tuple[PolicyContext, UserProfile]:
    """Load authoritative safety policy from the authenticated user's DB profile.

    Optional query parameters can ONLY tighten restrictions, never loosen them.
    """
    profile = session.get(UserProfile, user.id)
    if profile is None:
        raise AppError(
            status_code=500,
            code="PROFILE_MISSING",
            message="Authenticated user profile is missing.",
        )

    user_allergens = sorted(
        session.execute(
            select(Allergen.code)
            .join(UserAllergen, UserAllergen.allergen_id == Allergen.id)
            .where(UserAllergen.user_id == user.id)
        )
        .scalars()
        .all()
    )
    base_policy = PolicyContext(
        diet=profile.diet,  # type: ignore[arg-type]
        excluded_allergens=tuple(user_allergens),
        budget_paise=profile.budget_paise,
    )
    extra = _parse_extra_allergens(exclude_allergens_raw)
    effective = base_policy.tighten(veg_only=veg_only, jain_only=jain_only, extra_allergens=extra)
    return effective, profile


def _applied_policy_response(policy: PolicyContext, profile: UserProfile) -> AppliedPolicyResponse:
    return AppliedPolicyResponse(
        diet=policy.diet,
        excluded_allergens=list(policy.excluded_allergens),
        profile_city=profile.city,
        budget_inr=profile.budget_paise // 100,
    )


def _load_restaurant_metadata(
    session: Session,
    restaurant_ids: Collection[int],
    policy: PolicyContext,
) -> tuple[dict[int, list[str]], dict[int, list[str]], dict[int, int], dict[int, int]]:
    """Batch-load cuisines, dish cuisines, safe available counts, and excluded counts."""
    if not restaurant_ids:
        return {}, {}, {}, {}

    ids = list(restaurant_ids)
    rest_cuisines: dict[int, list[str]] = defaultdict(list)
    for rid, cname in session.execute(
        select(RestaurantCuisine.restaurant_id, Cuisine.name)
        .join(Cuisine, Cuisine.id == RestaurantCuisine.cuisine_id)
        .where(RestaurantCuisine.restaurant_id.in_(ids))
        .order_by(Cuisine.name)
    ).all():
        rest_cuisines[rid].append(cname)

    dish_cuisines: dict[int, list[str]] = defaultdict(list)
    for rid, cname in session.execute(
        select(Dish.restaurant_id, Cuisine.name)
        .join(Cuisine, Cuisine.id == Dish.cuisine_id)
        .where(Dish.restaurant_id.in_(ids))
        .distinct()
        .order_by(Cuisine.name)
    ).all():
        dish_cuisines[rid].append(cname)

    policy_pred = build_dish_policy_sql_predicate(policy)
    totals: dict[int, int] = {}
    safe_avail: dict[int, int] = {}
    safe_total: dict[int, int] = {}

    for rid, total_cnt, safe_cnt, safe_avail_cnt in session.execute(
        select(
            Dish.restaurant_id,
            func.count(Dish.id),
            func.sum(case((policy_pred, 1), else_=0)),
            func.sum(case((and_(policy_pred, Dish.available.is_(True)), 1), else_=0)),
        )
        .where(Dish.restaurant_id.in_(ids))
        .group_by(Dish.restaurant_id)
    ).all():
        totals[rid] = int(total_cnt or 0)
        safe_total[rid] = int(safe_cnt or 0)
        safe_avail[rid] = int(safe_avail_cnt or 0)

    excluded = {rid: max(0, totals.get(rid, 0) - safe_total.get(rid, 0)) for rid in ids}
    return rest_cuisines, dish_cuisines, safe_avail, excluded


def _build_restaurant_summary(
    rest: Restaurant,
    *,
    cuisines: list[str],
    dish_cuisines: list[str],
    safe_available_dish_count: int,
    excluded_by_policy_count: int,
    user_lat: float | None,
    user_lon: float | None,
) -> RestaurantSummaryResponse:
    eta = estimate_eta(
        int(rest.avg_prep_time),
        user_lat=user_lat,
        user_lon=user_lon,
        restaurant_lat=rest.latitude,
        restaurant_lon=rest.longitude,
    )
    return RestaurantSummaryResponse(
        id=rest.id,
        name=rest.name,
        city=rest.city,
        description=sanitize_untrusted_text(rest.description),
        description_trust=UNTRUSTED_TRUST_LEVEL,
        description_policy=UNTRUSTED_TEXT_POLICY,
        cuisines=cuisines,
        dish_cuisines=dish_cuisines,
        rating=float(rest.rating),
        is_open=bool(rest.is_open),
        orderable=bool(rest.is_open),
        address=rest.address,
        latitude=rest.latitude,
        longitude=rest.longitude,
        avg_prep_time=int(rest.avg_prep_time),
        safe_available_dish_count=safe_available_dish_count,
        excluded_by_policy_count=excluded_by_policy_count,
        eta=EtaResponse(**eta.__dict__),
    )


def list_cities(session: Session) -> list[CitySummaryResponse]:
    rows = session.execute(
        select(
            Restaurant.city,
            func.count(Restaurant.id),
            func.sum(case((Restaurant.is_open.is_(True), 1), else_=0)),
        )
        .group_by(Restaurant.city)
        .order_by(Restaurant.city)
    ).all()
    return [
        CitySummaryResponse(
            city=city,
            total_restaurants=int(total or 0),
            open_restaurants=int(open_cnt or 0),
        )
        for city, total, open_cnt in rows
    ]


def list_cuisines(session: Session) -> list[CuisineSummaryResponse]:
    rows = session.execute(select(Cuisine).order_by(Cuisine.name)).scalars().all()
    return [CuisineSummaryResponse(slug=c.slug, name=c.name) for c in rows]


def list_allergens(session: Session) -> list[AllergenSummaryResponse]:
    rows = session.execute(select(Allergen).order_by(Allergen.code)).scalars().all()
    return [AllergenSummaryResponse(code=a.code, label=a.label or allergen_label(a.code)) for a in rows]


def search_restaurants(
    session: Session,
    user: User,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    q: str | None = None,
    include_closed: bool = False,
    min_rating: float | None = None,
    max_prep_time: int | None = None,
    max_dish_price: int | None = None,
    only_with_safe_dishes: bool = True,
    veg_only: bool = False,
    jain_only: bool = False,
    exclude_allergens: str | None = None,
    user_lat: float | None = None,
    user_lon: float | None = None,
    sort: str = "rating",
    page: int = 1,
    page_size: int = 20,
) -> RestaurantListResponse:
    _validate_coords_pair(user_lat, user_lon)
    policy, profile = load_user_policy_context(
        session,
        user,
        veg_only=veg_only,
        jain_only=jain_only,
        exclude_allergens_raw=exclude_allergens,
    )

    city_filter = " ".join((city if city is not None else profile.city).strip().split())
    if not city_filter:
        city_filter = profile.city

    policy_pred = build_dish_policy_sql_predicate(policy)
    stmt = select(Restaurant).where(func.lower(Restaurant.city) == city_filter.lower())

    if not include_closed:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if max_prep_time is not None:
        stmt = stmt.where(Restaurant.avg_prep_time <= max_prep_time)

    if cuisine and cuisine.strip():
        cuisine_lower = cuisine.strip().lower()
        rest_cuisine_match = exists(
            select(RestaurantCuisine.restaurant_id)
            .join(Cuisine, Cuisine.id == RestaurantCuisine.cuisine_id)
            .where(
                RestaurantCuisine.restaurant_id == Restaurant.id,
                or_(func.lower(Cuisine.name) == cuisine_lower, func.lower(Cuisine.slug) == cuisine_lower),
            )
        )
        # Also match dish cuisines (e.g., 'Coastal' appears on Prawn Masala dishes only).
        dish_cuisine_match = exists(
            select(Dish.id)
            .join(Cuisine, Cuisine.id == Dish.cuisine_id)
            .where(
                Dish.restaurant_id == Restaurant.id,
                Dish.available.is_(True),
                policy_pred,
                or_(func.lower(Cuisine.name) == cuisine_lower, func.lower(Cuisine.slug) == cuisine_lower),
            )
        )
        stmt = stmt.where(or_(rest_cuisine_match, dish_cuisine_match))

    if q and q.strip():
        pattern = f"%{_escape_like(q.strip())}%"
        name_match = Restaurant.name.ilike(pattern, escape="\\")
        rest_cuisine_kw = exists(
            select(RestaurantCuisine.restaurant_id)
            .join(Cuisine, Cuisine.id == RestaurantCuisine.cuisine_id)
            .where(
                RestaurantCuisine.restaurant_id == Restaurant.id,
                Cuisine.name.ilike(pattern, escape="\\"),
            )
        )
        eligible_dish_kw = exists(
            select(Dish.id).where(
                Dish.restaurant_id == Restaurant.id,
                Dish.available.is_(True),
                policy_pred,
                Dish.name.ilike(pattern, escape="\\"),
            )
        )
        stmt = stmt.where(or_(name_match, rest_cuisine_kw, eligible_dish_kw))

    if max_dish_price is not None:
        max_price_paise = max_dish_price * 100
        stmt = stmt.where(
            exists(
                select(Dish.id).where(
                    Dish.restaurant_id == Restaurant.id,
                    Dish.available.is_(True),
                    policy_pred,
                    Dish.price_paise <= max_price_paise,
                )
            )
        )
    elif only_with_safe_dishes:
        stmt = stmt.where(
            exists(
                select(Dish.id).where(
                    Dish.restaurant_id == Restaurant.id,
                    Dish.available.is_(True),
                    policy_pred,
                )
            )
        )

    restaurants = session.execute(stmt).scalars().all()
    rest_ids = [r.id for r in restaurants]
    rest_cuisines, dish_cuisines, safe_avail, excluded = _load_restaurant_metadata(session, rest_ids, policy)

    summaries = [
        _build_restaurant_summary(
            rest,
            cuisines=rest_cuisines.get(rest.id, []),
            dish_cuisines=dish_cuisines.get(rest.id, []),
            safe_available_dish_count=safe_avail.get(rest.id, 0),
            excluded_by_policy_count=excluded.get(rest.id, 0),
            user_lat=user_lat,
            user_lon=user_lon,
        )
        for rest in restaurants
    ]

    if sort == "prep_time":
        summaries.sort(key=lambda r: (r.avg_prep_time, -r.rating, r.name.lower()))
    elif sort == "eta":
        summaries.sort(key=lambda r: (r.eta.estimated_total_minutes, -r.rating, r.name.lower()))
    elif sort == "name":
        summaries.sort(key=lambda r: r.name.lower())
    else:
        summaries.sort(key=lambda r: (-r.rating, r.avg_prep_time, r.name.lower()))

    total = len(summaries)
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    start = (page - 1) * page_size
    page_items = summaries[start : start + page_size]

    return RestaurantListResponse(
        items=page_items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        city_filter=city_filter,
        applied_policy=_applied_policy_response(policy, profile),
    )


def get_restaurant_detail(
    session: Session,
    user: User,
    restaurant_id: int,
    settings: Settings,
    *,
    user_lat: float | None = None,
    user_lon: float | None = None,
) -> RestaurantDetailResponse:
    _validate_coords_pair(user_lat, user_lon)
    rest = session.get(Restaurant, restaurant_id)
    if rest is None:
        raise AppError(
            status_code=404,
            code="RESTAURANT_NOT_FOUND",
            message=f"Restaurant {restaurant_id} was not found.",
        )

    policy, profile = load_user_policy_context(session, user)
    rest_cuisines, dish_cuisines, safe_avail, excluded = _load_restaurant_metadata(session, [rest.id], policy)
    summary = _build_restaurant_summary(
        rest,
        cuisines=rest_cuisines.get(rest.id, []),
        dish_cuisines=dish_cuisines.get(rest.id, []),
        safe_available_dish_count=safe_avail.get(rest.id, 0),
        excluded_by_policy_count=excluded.get(rest.id, 0),
        user_lat=user_lat,
        user_lon=user_lon,
    )
    return RestaurantDetailResponse(
        **summary.model_dump(),
        delivery_info=_build_delivery_info(settings),
        applied_policy=_applied_policy_response(policy, profile),
    )


def get_restaurant_menu(
    session: Session,
    user: User,
    restaurant_id: int,
    settings: Settings,
    *,
    cuisine: str | None = None,
    q: str | None = None,
    max_price: int | None = None,
    max_spice: int | None = None,
    include_unavailable: bool = False,
    within_budget_only: bool = False,
    veg_only: bool = False,
    jain_only: bool = False,
    exclude_allergens: str | None = None,
    user_lat: float | None = None,
    user_lon: float | None = None,
    sort: str = "rating",
    page: int = 1,
    page_size: int = 25,
) -> RestaurantMenuResponse:
    _validate_coords_pair(user_lat, user_lon)
    rest = session.get(Restaurant, restaurant_id)
    if rest is None:
        raise AppError(
            status_code=404,
            code="RESTAURANT_NOT_FOUND",
            message=f"Restaurant {restaurant_id} was not found.",
        )

    policy, profile = load_user_policy_context(
        session,
        user,
        veg_only=veg_only,
        jain_only=jain_only,
        exclude_allergens_raw=exclude_allergens,
    )
    rest_cuisines, dish_cuisines, safe_avail, excluded = _load_restaurant_metadata(session, [rest.id], policy)
    summary = _build_restaurant_summary(
        rest,
        cuisines=rest_cuisines.get(rest.id, []),
        dish_cuisines=dish_cuisines.get(rest.id, []),
        safe_available_dish_count=safe_avail.get(rest.id, 0),
        excluded_by_policy_count=excluded.get(rest.id, 0),
        user_lat=user_lat,
        user_lon=user_lon,
    )

    rows = session.execute(
        select(Dish, Cuisine.name)
        .join(Cuisine, Cuisine.id == Dish.cuisine_id)
        .where(Dish.restaurant_id == restaurant_id)
    ).all()

    dish_ids = [dish.id for dish, _cname in rows]
    dish_allergens_map: dict[int, list[str]] = defaultdict(list)
    if dish_ids:
        for did, acode in session.execute(
            select(DishAllergen.dish_id, Allergen.code)
            .join(Allergen, Allergen.id == DishAllergen.allergen_id)
            .where(DishAllergen.dish_id.in_(dish_ids))
            .order_by(Allergen.code)
        ).all():
            dish_allergens_map[did].append(acode)

    eligible_items: list[MenuDishResponse] = []
    excluded_by_policy_count = 0
    unavailable_count = 0

    cuisine_lower = cuisine.strip().lower() if cuisine and cuisine.strip() else None
    q_lower = q.strip().lower() if q and q.strip() else None
    max_price_paise = max_price * 100 if max_price is not None else None

    for dish, cname in rows:
        allergens = dish_allergens_map.get(dish.id, [])
        # Evaluate dietary & allergen safety strictly via the reusable policy engine.
        safety = evaluate_dish_policy(
            policy,
            dish_diet_type=dish.diet_type,
            dish_is_veg=bool(dish.is_veg),
            dish_is_jain=bool(dish.is_jain),
            dish_allergens=allergens,
        )
        if not safety.eligible:
            excluded_by_policy_count += 1
            continue

        if not dish.available:
            unavailable_count += 1
            if not include_unavailable:
                continue

        if cuisine_lower and cname.lower() != cuisine_lower:
            continue
        if q_lower and q_lower not in dish.name.lower() and q_lower not in cname.lower():
            continue
        if max_price_paise is not None and dish.price_paise > max_price_paise:
            continue
        if max_spice is not None and dish.spice_level > max_spice:
            continue

        tax_paise, fee_paise, total_paise = settings.compute_order_totals(dish.price_paise)
        within_budget = total_paise <= profile.budget_paise
        if within_budget_only and not within_budget:
            continue

        non_orderable_reasons: list[str] = []
        if not rest.is_open:
            non_orderable_reasons.append("RESTAURANT_CLOSED")
        if not dish.available:
            non_orderable_reasons.append("DISH_UNAVAILABLE")

        dish_eta = estimate_eta(
            int(dish.prep_time),
            user_lat=user_lat,
            user_lon=user_lon,
            restaurant_lat=rest.latitude,
            restaurant_lon=rest.longitude,
        )

        eligible_items.append(
            MenuDishResponse(
                id=dish.id,
                restaurant_id=dish.restaurant_id,
                name=dish.name,
                # Preserved synthetic dataset does not include per-dish descriptions.
                description="",
                description_trust=UNTRUSTED_TRUST_LEVEL,
                description_policy=UNTRUSTED_TEXT_POLICY,
                cuisine=cname,
                diet_type=dish.diet_type,  # type: ignore[arg-type]
                is_veg=bool(dish.is_veg),
                is_jain=bool(dish.is_jain),
                spice_level=int(dish.spice_level),
                allergens=allergens,
                allergen_status=safety.allergen_status,
                price_inr=dish.price_paise // 100,
                price_paise=dish.price_paise,
                estimated_tax_inr=_paise_to_inr(tax_paise),
                estimated_delivery_fee_inr=_paise_to_inr(fee_paise),
                estimated_order_total_inr=_paise_to_inr(total_paise),
                within_user_budget=within_budget,
                prep_time=int(dish.prep_time),
                rating=float(dish.rating),
                available=bool(dish.available),
                orderable=len(non_orderable_reasons) == 0,
                non_orderable_reasons=non_orderable_reasons,
                eta=EtaResponse(**dish_eta.__dict__),
            )
        )

    if sort == "price_asc":
        eligible_items.sort(key=lambda d: (d.price_paise, -d.rating, d.name.lower()))
    elif sort == "price_desc":
        eligible_items.sort(key=lambda d: (-d.price_paise, -d.rating, d.name.lower()))
    elif sort == "prep_time":
        eligible_items.sort(key=lambda d: (d.prep_time, -d.rating, d.name.lower()))
    elif sort == "name":
        eligible_items.sort(key=lambda d: d.name.lower())
    else:
        eligible_items.sort(key=lambda d: (-d.rating, d.price_paise, d.name.lower()))

    total = len(eligible_items)
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    start = (page - 1) * page_size
    page_items = eligible_items[start : start + page_size]

    return RestaurantMenuResponse(
        restaurant=summary,
        items=page_items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        excluded_by_policy_count=excluded_by_policy_count,
        unavailable_count=unavailable_count,
        delivery_info=_build_delivery_info(settings),
        applied_policy=_applied_policy_response(policy, profile),
    )


def _load_dish_allergens(session: Session, dish_ids: Collection[int]) -> dict[int, list[str]]:
    result: dict[int, list[str]] = defaultdict(list)
    if dish_ids:
        for did, acode in session.execute(
            select(DishAllergen.dish_id, Allergen.code)
            .join(Allergen, Allergen.id == DishAllergen.allergen_id)
            .where(DishAllergen.dish_id.in_(list(dish_ids)))
            .order_by(Allergen.code)
        ).all():
            result[did].append(acode)
    return result


def _build_dish_result(
    dish: Dish,
    cuisine_name: str,
    rest: Restaurant,
    allergens: list[str],
    policy: PolicyContext,
    profile: UserProfile,
    settings: Settings,
    *,
    user_lat: float | None,
    user_lon: float | None,
) -> tuple[DishSearchResultResponse, DishPolicyCheckResponse]:
    safety = evaluate_dish_policy(
        policy,
        dish_diet_type=dish.diet_type,
        dish_is_veg=bool(dish.is_veg),
        dish_is_jain=bool(dish.is_jain),
        dish_allergens=allergens,
        restaurant_is_open=bool(rest.is_open),
        dish_available=bool(dish.available),
    )
    tax_paise, fee_paise, total_paise = settings.compute_order_totals(dish.price_paise)
    non_orderable_reasons: list[str] = []
    if not rest.is_open:
        non_orderable_reasons.append("RESTAURANT_CLOSED")
    if not dish.available:
        non_orderable_reasons.append("DISH_UNAVAILABLE")
    dish_eta = estimate_eta(
        int(dish.prep_time),
        user_lat=user_lat,
        user_lon=user_lon,
        restaurant_lat=rest.latitude,
        restaurant_lon=rest.longitude,
    )
    item = DishSearchResultResponse(
        id=dish.id,
        restaurant_id=dish.restaurant_id,
        name=dish.name,
        # Preserved synthetic dataset does not include per-dish descriptions.
        description="",
        description_trust=UNTRUSTED_TRUST_LEVEL,
        description_policy=UNTRUSTED_TEXT_POLICY,
        cuisine=cuisine_name,
        diet_type=dish.diet_type,  # type: ignore[arg-type]
        is_veg=bool(dish.is_veg),
        is_jain=bool(dish.is_jain),
        spice_level=int(dish.spice_level),
        allergens=allergens,
        allergen_status=safety.allergen_status,
        price_inr=dish.price_paise // 100,
        price_paise=dish.price_paise,
        estimated_tax_inr=_paise_to_inr(tax_paise),
        estimated_delivery_fee_inr=_paise_to_inr(fee_paise),
        estimated_order_total_inr=_paise_to_inr(total_paise),
        within_user_budget=total_paise <= profile.budget_paise,
        prep_time=int(dish.prep_time),
        rating=float(dish.rating),
        available=bool(dish.available),
        orderable=safety.eligible,
        non_orderable_reasons=non_orderable_reasons,
        eta=EtaResponse(**dish_eta.__dict__),
        restaurant_name=sanitize_untrusted_text(rest.name, max_length=255),
        restaurant_city=rest.city,
        restaurant_is_open=bool(rest.is_open),
    )
    return item, DishPolicyCheckResponse(eligible=safety.eligible, reasons=list(safety.reasons))


def search_dishes(
    session: Session,
    user: User,
    settings: Settings,
    *,
    q: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    max_price: int | None = None,
    max_spice: int | None = None,
    min_rating: float | None = None,
    max_prep_time: int | None = None,
    restaurant_id: int | None = None,
    within_budget_only: bool = True,
    veg_only: bool = False,
    jain_only: bool = False,
    exclude_allergens: str | None = None,
    user_lat: float | None = None,
    user_lon: float | None = None,
    sort: str = "rating",
    page: int = 1,
    page_size: int = 25,
) -> DishSearchResponse:
    """Cross-restaurant dish search. Only policy-safe, available dishes at open restaurants are returned."""
    _validate_coords_pair(user_lat, user_lon)
    policy, profile = load_user_policy_context(
        session,
        user,
        veg_only=veg_only,
        jain_only=jain_only,
        exclude_allergens_raw=exclude_allergens,
    )
    city_filter = " ".join((city if city is not None else profile.city).strip().split()) or profile.city

    conditions = [
        build_dish_policy_sql_predicate(policy),
        func.lower(Restaurant.city) == city_filter.lower(),
        Restaurant.is_open.is_(True),
        Dish.available.is_(True),
    ]
    if q and q.strip():
        pattern = f"%{_escape_like(q.strip().lower())}%"
        conditions.append(
            or_(
                func.lower(Dish.name).like(pattern, escape="\\"),
                func.lower(Cuisine.name).like(pattern, escape="\\"),
            )
        )
    if cuisine and cuisine.strip():
        cuisine_key = cuisine.strip().lower()
        conditions.append(or_(func.lower(Cuisine.name) == cuisine_key, func.lower(Cuisine.slug) == cuisine_key))
    if max_price is not None:
        conditions.append(Dish.price_paise <= max_price * 100)
    if max_spice is not None:
        conditions.append(Dish.spice_level <= max_spice)
    if min_rating is not None:
        conditions.append(Dish.rating >= min_rating)
    if max_prep_time is not None:
        conditions.append(Dish.prep_time <= max_prep_time)
    if restaurant_id is not None:
        conditions.append(Dish.restaurant_id == restaurant_id)
    if within_budget_only:
        # Largest dish price whose single-item order total (tax + delivery) fits the user's budget.
        lo, hi = 0, profile.budget_paise
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if settings.compute_order_totals(mid)[2] <= profile.budget_paise:
                lo = mid
            else:
                hi = mid - 1
        max_affordable = lo
        conditions.append(Dish.price_paise <= max_affordable)

    base = (
        select(Dish, Cuisine.name, Restaurant)
        .join(Cuisine, Cuisine.id == Dish.cuisine_id)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(and_(*conditions))
    )
    total = int(session.execute(select(func.count()).select_from(base.subquery())).scalar_one())

    order_by = {
        "price_asc": (Dish.price_paise.asc(), Dish.rating.desc(), Dish.id.asc()),
        "price_desc": (Dish.price_paise.desc(), Dish.rating.desc(), Dish.id.asc()),
        "prep_time": (Dish.prep_time.asc(), Dish.rating.desc(), Dish.id.asc()),
        "name": (func.lower(Dish.name).asc(), Dish.id.asc()),
    }.get(sort, (Dish.rating.desc(), Dish.price_paise.asc(), Dish.id.asc()))
    rows = session.execute(base.order_by(*order_by).offset((page - 1) * page_size).limit(page_size)).all()

    allergens_map = _load_dish_allergens(session, [dish.id for dish, _c, _r in rows])
    items = [
        _build_dish_result(
            dish,
            cname,
            rest,
            allergens_map.get(dish.id, []),
            policy,
            profile,
            settings,
            user_lat=user_lat,
            user_lon=user_lon,
        )[0]
        for dish, cname, rest in rows
    ]
    return DishSearchResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=math.ceil(total / page_size) if total > 0 else 0,
        city_filter=city_filter,
        delivery_info=_build_delivery_info(settings),
        applied_policy=_applied_policy_response(policy, profile),
    )


def get_dish_detail(
    session: Session,
    user: User,
    dish_id: int,
    settings: Settings,
    *,
    user_lat: float | None = None,
    user_lon: float | None = None,
) -> DishDetailResponse:
    """Single dish detail. Ineligible dishes are returned with explicit denial reasons, never as safe."""
    _validate_coords_pair(user_lat, user_lon)
    row = session.execute(
        select(Dish, Cuisine.name, Restaurant)
        .join(Cuisine, Cuisine.id == Dish.cuisine_id)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(Dish.id == dish_id)
    ).one_or_none()
    if row is None:
        raise AppError(status_code=404, code="DISH_NOT_FOUND", message=f"Dish {dish_id} was not found.")
    dish, cname, rest = row
    policy, profile = load_user_policy_context(session, user)
    item, policy_check = _build_dish_result(
        dish,
        cname,
        rest,
        _load_dish_allergens(session, [dish.id]).get(dish.id, []),
        policy,
        profile,
        settings,
        user_lat=user_lat,
        user_lon=user_lon,
    )
    return DishDetailResponse(
        **item.model_dump(),
        policy_check=policy_check,
        delivery_info=_build_delivery_info(settings),
        applied_policy=_applied_policy_response(policy, profile),
    )
