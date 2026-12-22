"""User-isolated cart management service with strict policy and single-restaurant enforcement."""

from __future__ import annotations

import uuid
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.dietary import PolicyContext, evaluate_dish_policy
from app.core.errors import AppError
from app.core.eta import estimate_eta
from app.db.models import (
    Allergen,
    AuditEvent,
    Cart,
    CartItem,
    Dish,
    DishAllergen,
    OrderConfirmation,
    Restaurant,
    User,
    UserProfile,
)
from app.schemas.cart import CartClearResponse, CartItemResponse, CartResponse
from app.schemas.catalog import AppliedPolicyResponse, EtaResponse
from app.services.catalog_service import load_user_policy_context

ACTIVE_CONFIRMATION_STATUSES = ("pending", "primary_confirmed", "ready")


def paise_to_inr_decimal(paise: int) -> Decimal:
    """Convert integer paise to exact 2-decimal-place INR Decimal (never binary float)."""
    return (Decimal(paise) / Decimal(100)).quantize(Decimal("0.01"))


def get_or_create_cart(session: Session, user_id: uuid.UUID) -> Cart:
    cart = session.execute(select(Cart).where(Cart.user_id == user_id)).scalar_one_or_none()
    if cart is None:
        cart = Cart(user_id=user_id, restaurant_id=None, version=1)
        session.add(cart)
        session.flush()
    return cart


def invalidate_active_confirmations(session: Session, user_id: uuid.UUID, *, reason: str) -> int:
    """Cancel any pending/primary_confirmed/ready confirmations belonging to the user."""
    active = (
        session.execute(
            select(OrderConfirmation).where(
                OrderConfirmation.user_id == user_id,
                OrderConfirmation.status.in_(ACTIVE_CONFIRMATION_STATUSES),
            )
        )
        .scalars()
        .all()
    )
    for conf in active:
        conf.status = "cancelled"
        session.add(
            AuditEvent(
                user_id=user_id,
                event_type="confirmation_invalidated",
                entity_type="order_confirmation",
                entity_id=str(conf.id),
                event_metadata={"reason": reason},
            )
        )
    return len(active)


def _load_dish_allergens_map(session: Session, dish_ids: list[int]) -> dict[int, list[str]]:
    allergens_map: dict[int, list[str]] = defaultdict(list)
    if not dish_ids:
        return allergens_map
    for did, code in session.execute(
        select(DishAllergen.dish_id, Allergen.code)
        .join(Allergen, Allergen.id == DishAllergen.allergen_id)
        .where(DishAllergen.dish_id.in_(dish_ids))
        .order_by(Allergen.code)
    ).all():
        allergens_map[did].append(code)
    return allergens_map


def validate_dish_for_user(
    session: Session,
    user: User,
    policy: PolicyContext,
    dish_id: int,
) -> tuple[Dish, Restaurant, list[str]]:
    """Fetch a dish and enforce existence, restaurant open, availability, diet, and allergens."""
    dish = session.get(Dish, dish_id)
    if dish is None:
        raise AppError(
            status_code=404,
            code="DISH_NOT_FOUND",
            message=f"Dish {dish_id} was not found.",
        )

    rest = session.get(Restaurant, dish.restaurant_id)
    if rest is None:
        raise AppError(
            status_code=404,
            code="RESTAURANT_NOT_FOUND",
            message=f"Restaurant {dish.restaurant_id} was not found.",
        )

    allergens = _load_dish_allergens_map(session, [dish.id]).get(dish.id, [])
    result = evaluate_dish_policy(
        policy,
        dish_diet_type=dish.diet_type,
        dish_is_veg=bool(dish.is_veg),
        dish_is_jain=bool(dish.is_jain),
        dish_allergens=allergens,
        dish_available=bool(dish.available),
        restaurant_is_open=bool(rest.is_open),
    )

    if not result.eligible:
        primary_reason = result.reasons[0]
        session.add(
            AuditEvent(
                user_id=user.id,
                event_type="policy_violation_blocked",
                entity_type="dish",
                entity_id=str(dish.id),
                event_metadata={
                    "restaurant_id": rest.id,
                    "reasons": list(result.reasons),
                    "user_diet": policy.diet,
                    "matched_allergens": list(result.matched_allergens),
                },
            )
        )
        session.commit()
        raise AppError(
            status_code=422,
            code=primary_reason,
            message=f"Dish '{dish.name}' cannot be added: {', '.join(result.reasons)}.",
            details={
                "dish_id": dish.id,
                "restaurant_id": rest.id,
                "reasons": list(result.reasons),
                "matched_allergens": list(result.matched_allergens),
            },
        )

    return dish, rest, allergens


def build_cart_response(
    session: Session,
    user: User,
    cart: Cart,
    settings: Settings,
    policy: PolicyContext,
    profile: UserProfile,
) -> CartResponse:
    cart_items = (
        session.execute(
            select(CartItem).where(CartItem.cart_id == cart.id).order_by(CartItem.added_at, CartItem.id)
        )
        .scalars()
        .all()
    )

    rest: Restaurant | None = session.get(Restaurant, cart.restaurant_id) if cart.restaurant_id is not None else None
    dish_ids = [ci.dish_id for ci in cart_items]
    dishes_by_id: dict[int, Dish] = {}
    if dish_ids:
        dishes_by_id = {
            d.id: d for d in session.execute(select(Dish).where(Dish.id.in_(dish_ids))).scalars().all()
        }
    allergens_map = _load_dish_allergens_map(session, dish_ids)

    response_items: list[CartItemResponse] = []
    subtotal_paise = 0
    total_qty = 0
    max_prep_time = 0

    for ci in cart_items:
        dish = dishes_by_id.get(ci.dish_id)
        if dish is None:
            continue
        unit_price_paise = int(dish.price_paise)
        qty = int(ci.quantity)
        line_total_paise = unit_price_paise * qty
        subtotal_paise += line_total_paise
        total_qty += qty
        max_prep_time = max(max_prep_time, int(dish.prep_time))
        response_items.append(
            CartItemResponse(
                dish_id=dish.id,
                dish_name=dish.name,
                diet_type=dish.diet_type,
                is_veg=bool(dish.is_veg),
                is_jain=bool(dish.is_jain),
                allergens=allergens_map.get(dish.id, []),
                quantity=qty,
                unit_price_paise=unit_price_paise,
                line_total_paise=line_total_paise,
                unit_price_inr=paise_to_inr_decimal(unit_price_paise),
                line_total_inr=paise_to_inr_decimal(line_total_paise),
                available=bool(dish.available),
                prep_time=int(dish.prep_time),
            )
        )

    tax_paise, delivery_fee_paise, total_paise = settings.compute_order_totals(subtotal_paise)
    eta_obj: EtaResponse | None = None
    if rest is not None and response_items:
        prep = max(max_prep_time, int(rest.avg_prep_time))
        eta_obj = EtaResponse(**estimate_eta(prep).__dict__)

    return CartResponse(
        cart_id=str(cart.id),
        version=cart.version,
        restaurant_id=rest.id if rest else None,
        restaurant_name=rest.name if rest else None,
        restaurant_is_open=bool(rest.is_open) if rest else None,
        items=response_items,
        item_count=total_qty,
        subtotal_paise=subtotal_paise,
        tax_paise=tax_paise,
        delivery_fee_paise=delivery_fee_paise,
        total_paise=total_paise,
        subtotal_inr=paise_to_inr_decimal(subtotal_paise),
        tax_inr=paise_to_inr_decimal(tax_paise),
        delivery_fee_inr=paise_to_inr_decimal(delivery_fee_paise),
        total_inr=paise_to_inr_decimal(total_paise),
        within_user_budget=total_paise <= profile.budget_paise,
        user_budget_inr=profile.budget_paise // 100,
        requires_high_value_confirm=settings.requires_high_value_confirm(total_paise),
        high_value_threshold_inr=paise_to_inr_decimal(settings.high_value_threshold_paise),
        eta=eta_obj,
        applied_policy=AppliedPolicyResponse(
            diet=policy.diet,
            excluded_allergens=list(policy.excluded_allergens),
            profile_city=profile.city,
            budget_inr=profile.budget_paise // 100,
        ),
    )


def get_cart(session: Session, user: User, settings: Settings) -> CartResponse:
    policy, profile = load_user_policy_context(session, user)
    cart = get_or_create_cart(session, user.id)
    session.commit()
    return build_cart_response(session, user, cart, settings, policy, profile)


def add_item_to_cart(
    session: Session,
    user: User,
    settings: Settings,
    *,
    dish_id: int,
    quantity: int,
    replace_cart_if_different_restaurant: bool = False,
) -> CartResponse:
    policy, profile = load_user_policy_context(session, user)
    dish, rest, _allergens = validate_dish_for_user(session, user, policy, dish_id)

    cart = get_or_create_cart(session, user.id)
    existing_items = session.execute(select(CartItem).where(CartItem.cart_id == cart.id)).scalars().all()

    if existing_items and cart.restaurant_id is not None and cart.restaurant_id != rest.id:
        if not replace_cart_if_different_restaurant:
            raise AppError(
                status_code=409,
                code="CART_RESTAURANT_CONFLICT",
                message=(
                    "Your cart contains dishes from another restaurant. "
                    "Clear your cart or set replace_cart_if_different_restaurant=true."
                ),
                details={
                    "current_restaurant_id": cart.restaurant_id,
                    "requested_restaurant_id": rest.id,
                },
            )
        for item in existing_items:
            session.delete(item)
        session.flush()
        existing_items = []

    cart.restaurant_id = rest.id
    existing_item = next((i for i in existing_items if i.dish_id == dish.id), None)
    if existing_item is not None:
        new_qty = int(existing_item.quantity) + quantity
        if new_qty > 50:
            raise AppError(
                status_code=422,
                code="QUANTITY_LIMIT_EXCEEDED",
                message="Maximum quantity per dish is 50.",
                details={"dish_id": dish.id, "max_quantity": 50},
            )
        existing_item.quantity = new_qty
    else:
        session.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=quantity))

    cart.version += 1
    invalidate_active_confirmations(session, user.id, reason="cart_modified")
    session.commit()
    return build_cart_response(session, user, cart, settings, policy, profile)


def update_cart_item_quantity(
    session: Session,
    user: User,
    settings: Settings,
    *,
    dish_id: int,
    quantity: int,
) -> CartResponse:
    policy, profile = load_user_policy_context(session, user)
    cart = get_or_create_cart(session, user.id)
    item = session.execute(
        select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id)
    ).scalar_one_or_none()

    if item is None:
        raise AppError(
            status_code=404,
            code="CART_ITEM_NOT_FOUND",
            message=f"Dish {dish_id} is not in your cart.",
        )

    if quantity == 0:
        session.delete(item)
        session.flush()
        remaining = session.execute(select(CartItem.id).where(CartItem.cart_id == cart.id)).first()
        if remaining is None:
            cart.restaurant_id = None
    else:
        # Revalidate dish availability and safety policy when modifying quantity.
        validate_dish_for_user(session, user, policy, dish_id)
        item.quantity = quantity

    cart.version += 1
    invalidate_active_confirmations(session, user.id, reason="cart_modified")
    session.commit()
    return build_cart_response(session, user, cart, settings, policy, profile)


def remove_cart_item(
    session: Session,
    user: User,
    settings: Settings,
    *,
    dish_id: int,
) -> CartResponse:
    return update_cart_item_quantity(session, user, settings, dish_id=dish_id, quantity=0)


def clear_cart(session: Session, user: User) -> CartClearResponse:
    cart = get_or_create_cart(session, user.id)
    items = session.execute(select(CartItem).where(CartItem.cart_id == cart.id)).scalars().all()
    for item in items:
        session.delete(item)
    cart.restaurant_id = None
    cart.version += 1
    invalidate_active_confirmations(session, user.id, reason="cart_cleared")
    session.commit()
    return CartClearResponse(cleared=True, cart_version=cart.version)
