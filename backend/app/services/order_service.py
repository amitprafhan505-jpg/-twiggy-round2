"""Order preview, two-tier confirmation binding, atomic order placement, and lifecycle service."""

from __future__ import annotations

import hashlib
import json
import math
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.dietary import PolicyContext
from app.core.errors import AppError
from app.core.eta import estimate_eta
from app.db.models import (
    AuditEvent,
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
    UserProfile,
)
from app.schemas.catalog import AppliedPolicyResponse, EtaResponse
from app.schemas.orders import (
    ConfirmationResponse,
    OrderItemResponse,
    OrderListResponse,
    OrderPreviewItemResponse,
    OrderResponse,
)
from app.services.cart_service import (
    ACTIVE_CONFIRMATION_STATUSES,
    get_or_create_cart,
    invalidate_active_confirmations,
    paise_to_inr_decimal,
    validate_dish_for_user,
)
from app.services.catalog_service import load_user_policy_context


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def compute_profile_fingerprint(policy: PolicyContext) -> str:
    """Compute a deterministic SHA-256 fingerprint of diet and excluded allergens."""
    canonical = f"{policy.diet}|{','.join(sorted(policy.excluded_allergens))}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_snapshot_hash(
    *,
    user_id: uuid.UUID,
    cart_id: uuid.UUID,
    cart_version: int,
    restaurant_id: int,
    total_paise: int,
    profile_fingerprint: str,
    items: list[dict[str, Any]],
) -> str:
    """Bind confirmation integrity to user, cart, version, contents, total, and profile."""
    canonical = json.dumps(
        {
            "user_id": str(user_id),
            "cart_id": str(cart_id),
            "cart_version": cart_version,
            "restaurant_id": restaurant_id,
            "total_paise": total_paise,
            "profile_fingerprint": profile_fingerprint,
            "items": sorted(
                [
                    {
                        "dish_id": int(item["dish_id"]),
                        "quantity": int(item["quantity"]),
                        "unit_price_paise": int(item["unit_price_paise"]),
                    }
                    for item in items
                ],
                key=lambda x: x["dish_id"],
            ),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _required_steps(status: str, requires_high_value: bool) -> list[str]:
    if status == "pending":
        if requires_high_value:
            return ["confirm_order", "confirm_high_value_order", "place_order"]
        return ["confirm_order", "place_order"]
    if status == "primary_confirmed" and requires_high_value:
        return ["confirm_high_value_order", "place_order"]
    if status == "ready":
        return ["place_order"]
    return []


def _evaluate_live_cart(
    session: Session,
    user: User,
    settings: Settings,
) -> tuple[Cart, Restaurant, list[dict[str, Any]], int, int, int, int, int, PolicyContext, UserProfile]:
    """Revalidate the user's cart against live restaurant, dish, price, diet, and allergen rules."""
    policy, profile = load_user_policy_context(session, user)
    cart = get_or_create_cart(session, user.id)
    cart_items = (
        session.execute(
            select(CartItem).where(CartItem.cart_id == cart.id).order_by(CartItem.added_at, CartItem.id)
        )
        .scalars()
        .all()
    )
    if not cart_items or cart.restaurant_id is None:
        raise AppError(
            status_code=422,
            code="CART_EMPTY",
            message="Your cart is empty. Add eligible dishes before previewing or placing an order.",
        )

    rest = session.get(Restaurant, cart.restaurant_id)
    if rest is None:
        raise AppError(status_code=404, code="RESTAURANT_NOT_FOUND", message="Cart restaurant no longer exists.")
    if not rest.is_open:
        raise AppError(
            status_code=422,
            code="RESTAURANT_CLOSED",
            message=f"Restaurant '{rest.name}' is currently closed.",
            details={"restaurant_id": rest.id},
        )

    snapshot_items: list[dict[str, Any]] = []
    subtotal_paise = 0
    max_prep = int(rest.avg_prep_time)

    for ci in cart_items:
        dish, _dish_rest, _allergens = validate_dish_for_user(session, user, policy, ci.dish_id)
        if dish.restaurant_id != rest.id:
            raise AppError(
                status_code=409,
                code="CART_RESTAURANT_CONFLICT",
                message="Cart items must belong to a single restaurant.",
            )
        unit_price_paise = int(dish.price_paise)
        qty = int(ci.quantity)
        line_total_paise = unit_price_paise * qty
        subtotal_paise += line_total_paise
        max_prep = max(max_prep, int(dish.prep_time))
        snapshot_items.append(
            {
                "dish_id": dish.id,
                "dish_name": dish.name,
                "diet_type": dish.diet_type,
                "quantity": qty,
                "unit_price_paise": unit_price_paise,
                "line_total_paise": line_total_paise,
            }
        )

    tax_paise, delivery_fee_paise, total_paise = settings.compute_order_totals(subtotal_paise)
    return cart, rest, snapshot_items, subtotal_paise, tax_paise, delivery_fee_paise, total_paise, max_prep, policy, profile


def _serialize_confirmation(
    conf: OrderConfirmation,
    *,
    restaurant_name: str,
    max_prep_time: int,
    settings: Settings,
    policy: PolicyContext,
    profile: UserProfile,
    effective_status: str | None = None,
) -> ConfirmationResponse:
    status_value = effective_status or conf.status
    items = [
        OrderPreviewItemResponse(
            dish_id=int(i["dish_id"]),
            dish_name=str(i["dish_name"]),
            diet_type=str(i["diet_type"]),
            quantity=int(i["quantity"]),
            unit_price_paise=int(i["unit_price_paise"]),
            line_total_paise=int(i["line_total_paise"]),
            unit_price_inr=paise_to_inr_decimal(int(i["unit_price_paise"])),
            line_total_inr=paise_to_inr_decimal(int(i["line_total_paise"])),
        )
        for i in conf.items_snapshot
    ]
    return ConfirmationResponse(
        confirmation_id=str(conf.id),
        status=status_value,
        cart_id=str(conf.cart_id),
        cart_version=conf.cart_version,
        restaurant_id=conf.restaurant_id,
        restaurant_name=restaurant_name,
        profile_fingerprint=conf.profile_fingerprint,
        snapshot_hash=conf.snapshot_hash,
        items=items,
        subtotal_paise=int(conf.subtotal_paise),
        tax_paise=int(conf.tax_paise),
        delivery_fee_paise=int(conf.delivery_fee_paise),
        total_paise=int(conf.total_paise),
        subtotal_inr=paise_to_inr_decimal(int(conf.subtotal_paise)),
        tax_inr=paise_to_inr_decimal(int(conf.tax_paise)),
        delivery_fee_inr=paise_to_inr_decimal(int(conf.delivery_fee_paise)),
        total_inr=paise_to_inr_decimal(int(conf.total_paise)),
        within_user_budget=int(conf.total_paise) <= profile.budget_paise,
        requires_high_value_confirm=bool(conf.requires_high_value_confirm),
        high_value_threshold_inr=paise_to_inr_decimal(settings.high_value_threshold_paise),
        primary_confirmed_at=_as_utc(conf.primary_confirmed_at) if conf.primary_confirmed_at else None,
        high_value_confirmed_at=_as_utc(conf.high_value_confirmed_at) if conf.high_value_confirmed_at else None,
        expires_at=_as_utc(conf.expires_at),
        required_steps=_required_steps(status_value, bool(conf.requires_high_value_confirm)),
        eta=EtaResponse(**estimate_eta(max_prep_time).__dict__),
        applied_policy=AppliedPolicyResponse(
            diet=policy.diet,
            excluded_allergens=list(policy.excluded_allergens),
            profile_city=profile.city,
            budget_inr=profile.budget_paise // 100,
        ),
    )


def _fetch_owned_confirmation(
    session: Session,
    user: User,
    confirmation_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> OrderConfirmation:
    stmt = select(OrderConfirmation).where(OrderConfirmation.id == confirmation_id)
    if for_update and session.bind is not None and session.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    conf = session.execute(stmt).scalar_one_or_none()
    if conf is None or conf.user_id != user.id:
        if conf is not None:
            session.add(
                AuditEvent(
                    user_id=user.id,
                    event_type="cross_user_access_denied",
                    entity_type="order_confirmation",
                    entity_id=str(confirmation_id),
                    event_metadata={"owner_mismatch": True},
                )
            )
            session.commit()
        raise AppError(
            status_code=404,
            code="CONFIRMATION_NOT_FOUND",
            message="Order confirmation was not found.",
        )
    return conf


def _verify_confirmation_matches_live_state(
    session: Session,
    user: User,
    conf: OrderConfirmation,
    settings: Settings,
) -> tuple[Cart, Restaurant, list[dict[str, Any]], int, PolicyContext, UserProfile]:
    cart, rest, live_items, _sub, _tax, _fee, live_total, max_prep, policy, profile = _evaluate_live_cart(
        session, user, settings
    )
    live_fp = compute_profile_fingerprint(policy)
    live_hash = compute_snapshot_hash(
        user_id=user.id,
        cart_id=cart.id,
        cart_version=cart.version,
        restaurant_id=rest.id,
        total_paise=live_total,
        profile_fingerprint=live_fp,
        items=live_items,
    )
    if (
        conf.cart_id != cart.id
        or conf.cart_version != cart.version
        or conf.restaurant_id != rest.id
        or int(conf.total_paise) != live_total
        or conf.profile_fingerprint != live_fp
        or conf.snapshot_hash != live_hash
    ):
        conf.status = "cancelled"
        session.add(
            AuditEvent(
                user_id=user.id,
                event_type="confirmation_invalidated",
                entity_type="order_confirmation",
                entity_id=str(conf.id),
                event_metadata={"reason": "state_drift_detected"},
            )
        )
        session.commit()
        raise AppError(
            status_code=409,
            code="CONFIRMATION_INVALIDATED",
            message="Cart, prices, or dietary profile changed since preview. Please preview your order again.",
        )
    return cart, rest, live_items, max_prep, policy, profile


def _check_not_expired(session: Session, conf: OrderConfirmation, now: datetime) -> None:
    if now > _as_utc(conf.expires_at):
        if conf.status in ACTIVE_CONFIRMATION_STATUSES:
            conf.status = "expired"
            session.add(
                AuditEvent(
                    user_id=conf.user_id,
                    event_type="confirmation_expired",
                    entity_type="order_confirmation",
                    entity_id=str(conf.id),
                    event_metadata={},
                )
            )
            session.commit()
        raise AppError(
            status_code=410,
            code="CONFIRMATION_EXPIRED",
            message="Order confirmation has expired. Please preview your order again.",
        )


def _generate_order_number() -> str:
    stamp = _utcnow().strftime("%Y%m%d")
    suffix = secrets.token_hex(4).upper()
    return f"TWG-{stamp}-{suffix}"


def _serialize_order(session: Session, order: Order) -> OrderResponse:
    rest = session.get(Restaurant, order.restaurant_id)
    items = (
        session.execute(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.id))
        .scalars()
        .all()
    )
    dish_ids = [i.dish_id for i in items]
    max_prep = int(rest.avg_prep_time) if rest else 20
    if dish_ids:
        dish_preps = session.execute(select(Dish.prep_time).where(Dish.id.in_(dish_ids))).scalars().all()
        if dish_preps:
            max_prep = max(max_prep, max(int(p) for p in dish_preps))

    return OrderResponse(
        id=str(order.id),
        order_number=order.order_number,
        restaurant_id=order.restaurant_id,
        restaurant_name=rest.name if rest else f"Restaurant {order.restaurant_id}",
        confirmation_id=str(order.confirmation_id),
        status=order.status,  # type: ignore[arg-type]
        items=[
            OrderItemResponse(
                dish_id=i.dish_id,
                dish_name=i.dish_name_snapshot,
                diet_type=i.diet_type_snapshot,
                unit_price_paise=int(i.unit_price_paise),
                quantity=int(i.quantity),
                line_total_paise=int(i.line_total_paise),
                unit_price_inr=paise_to_inr_decimal(int(i.unit_price_paise)),
                line_total_inr=paise_to_inr_decimal(int(i.line_total_paise)),
            )
            for i in items
        ],
        subtotal_paise=int(order.subtotal_paise),
        tax_paise=int(order.tax_paise),
        delivery_fee_paise=int(order.delivery_fee_paise),
        total_paise=int(order.total_paise),
        subtotal_inr=paise_to_inr_decimal(int(order.subtotal_paise)),
        tax_inr=paise_to_inr_decimal(int(order.tax_paise)),
        delivery_fee_inr=paise_to_inr_decimal(int(order.delivery_fee_paise)),
        total_inr=paise_to_inr_decimal(int(order.total_paise)),
        delivery_address=order.delivery_address,
        eta=EtaResponse(**estimate_eta(max_prep).__dict__),
        placed_at=_as_utc(order.placed_at),
    )


def preview_order(session: Session, user: User, settings: Settings) -> ConfirmationResponse:
    """Revalidate cart, calculate authoritative totals, and create a pending confirmation ID."""
    cart, rest, items, subtotal_paise, tax_paise, fee_paise, total_paise, max_prep, policy, profile = (
        _evaluate_live_cart(session, user, settings)
    )
    invalidate_active_confirmations(session, user.id, reason="superseded_by_new_preview")

    profile_fp = compute_profile_fingerprint(policy)
    snapshot_hash = compute_snapshot_hash(
        user_id=user.id,
        cart_id=cart.id,
        cart_version=cart.version,
        restaurant_id=rest.id,
        total_paise=total_paise,
        profile_fingerprint=profile_fp,
        items=items,
    )
    now = _utcnow()
    expires_at = now + timedelta(seconds=settings.confirmation_ttl_seconds)

    conf = OrderConfirmation(
        id=uuid.uuid4(),
        user_id=user.id,
        cart_id=cart.id,
        restaurant_id=rest.id,
        cart_version=cart.version,
        profile_fingerprint=profile_fp,
        snapshot_hash=snapshot_hash,
        items_snapshot=items,
        subtotal_paise=subtotal_paise,
        tax_paise=tax_paise,
        delivery_fee_paise=fee_paise,
        total_paise=total_paise,
        requires_high_value_confirm=settings.requires_high_value_confirm(total_paise),
        status="pending",
        created_at=now,
        expires_at=expires_at,
    )
    session.add(conf)
    session.add(
        AuditEvent(
            user_id=user.id,
            event_type="order_preview_created",
            entity_type="order_confirmation",
            entity_id=str(conf.id),
            event_metadata={
                "cart_version": cart.version,
                "total_paise": total_paise,
                "requires_high_value_confirm": conf.requires_high_value_confirm,
            },
        )
    )
    session.commit()

    return _serialize_confirmation(
        conf,
        restaurant_name=rest.name,
        max_prep_time=max_prep,
        settings=settings,
        policy=policy,
        profile=profile,
    )


def get_confirmation(
    session: Session,
    user: User,
    confirmation_id: uuid.UUID,
    settings: Settings,
) -> ConfirmationResponse:
    conf = _fetch_owned_confirmation(session, user, confirmation_id)
    rest = session.get(Restaurant, conf.restaurant_id)
    policy, profile = load_user_policy_context(session, user)

    now = _utcnow()
    effective_status = conf.status
    if conf.status in ACTIVE_CONFIRMATION_STATUSES and now > _as_utc(conf.expires_at):
        effective_status = "expired"

    return _serialize_confirmation(
        conf,
        restaurant_name=rest.name if rest else f"Restaurant {conf.restaurant_id}",
        max_prep_time=int(rest.avg_prep_time) if rest else 20,
        settings=settings,
        policy=policy,
        profile=profile,
        effective_status=effective_status,
    )


def confirm_order(
    session: Session,
    user: User,
    confirmation_id: uuid.UUID,
    *,
    explicit_confirm: bool,
    settings: Settings,
) -> ConfirmationResponse:
    if not explicit_confirm:
        raise AppError(
            status_code=422,
            code="EXPLICIT_CONFIRMATION_REQUIRED",
            message="explicit_confirm must be true to confirm an order.",
        )

    conf = _fetch_owned_confirmation(session, user, confirmation_id, for_update=True)
    now = _utcnow()
    if conf.status == "consumed":
        raise AppError(status_code=409, code="CONFIRMATION_ALREADY_USED", message="Confirmation already used.")
    if conf.status == "cancelled":
        raise AppError(status_code=409, code="CONFIRMATION_INVALIDATED", message="Confirmation was invalidated.")
    _check_not_expired(session, conf, now)
    if conf.status != "pending":
        raise AppError(
            status_code=409,
            code="INVALID_CONFIRMATION_STATE",
            message=f"Confirmation cannot be confirmed from status '{conf.status}'.",
        )

    _cart, rest, _items, max_prep, policy, profile = _verify_confirmation_matches_live_state(
        session, user, conf, settings
    )

    conf.primary_confirmed_at = now
    conf.status = "primary_confirmed" if conf.requires_high_value_confirm else "ready"
    session.add(
        AuditEvent(
            user_id=user.id,
            event_type="order_primary_confirmed",
            entity_type="order_confirmation",
            entity_id=str(conf.id),
            event_metadata={"requires_high_value_confirm": bool(conf.requires_high_value_confirm)},
        )
    )
    session.commit()

    return _serialize_confirmation(
        conf,
        restaurant_name=rest.name,
        max_prep_time=max_prep,
        settings=settings,
        policy=policy,
        profile=profile,
    )


def confirm_high_value_order(
    session: Session,
    user: User,
    confirmation_id: uuid.UUID,
    *,
    high_value_confirm: bool,
    acknowledged_total_inr: Decimal,
    settings: Settings,
) -> ConfirmationResponse:
    if not high_value_confirm:
        raise AppError(
            status_code=422,
            code="HIGH_VALUE_CONFIRMATION_REQUIRED",
            message="high_value_confirm must be true for orders exceeding ₹2,000.",
        )

    conf = _fetch_owned_confirmation(session, user, confirmation_id, for_update=True)
    now = _utcnow()
    if conf.status == "consumed":
        raise AppError(status_code=409, code="CONFIRMATION_ALREADY_USED", message="Confirmation already used.")
    if conf.status == "cancelled":
        raise AppError(status_code=409, code="CONFIRMATION_INVALIDATED", message="Confirmation was invalidated.")
    _check_not_expired(session, conf, now)

    if not conf.requires_high_value_confirm:
        raise AppError(
            status_code=409,
            code="HIGH_VALUE_CONFIRM_NOT_REQUIRED",
            message="This order does not exceed the high-value threshold.",
        )
    if conf.status != "primary_confirmed":
        raise AppError(
            status_code=409,
            code="INVALID_CONFIRMATION_STATE",
            message="Complete primary confirmation before high-value confirmation.",
        )

    try:
        acknowledged_paise = int((acknowledged_total_inr * Decimal(100)).to_integral_exact())
    except (InvalidOperation, ValueError) as exc:
        raise AppError(
            status_code=422,
            code="INVALID_AMOUNT",
            message="acknowledged_total_inr must be a valid amount with at most 2 decimal places.",
        ) from exc

    if acknowledged_paise != int(conf.total_paise):
        raise AppError(
            status_code=422,
            code="ACKNOWLEDGED_TOTAL_MISMATCH",
            message="acknowledged_total_inr does not match the authoritative order total.",
            details={"expected_total_inr": str(paise_to_inr_decimal(int(conf.total_paise)))},
        )

    _cart, rest, _items, max_prep, policy, profile = _verify_confirmation_matches_live_state(
        session, user, conf, settings
    )

    conf.high_value_confirmed_at = now
    conf.status = "ready"
    session.add(
        AuditEvent(
            user_id=user.id,
            event_type="high_value_confirmed",
            entity_type="order_confirmation",
            entity_id=str(conf.id),
            event_metadata={"total_paise": int(conf.total_paise)},
        )
    )
    session.commit()

    return _serialize_confirmation(
        conf,
        restaurant_name=rest.name,
        max_prep_time=max_prep,
        settings=settings,
        policy=policy,
        profile=profile,
    )


def cancel_confirmation(session: Session, user: User, confirmation_id: uuid.UUID) -> dict[str, str]:
    conf = _fetch_owned_confirmation(session, user, confirmation_id, for_update=True)
    if conf.status == "consumed":
        raise AppError(
            status_code=409,
            code="CONFIRMATION_ALREADY_USED",
            message="Consumed confirmation cannot be cancelled.",
        )
    conf.status = "cancelled"
    session.add(
        AuditEvent(
            user_id=user.id,
            event_type="confirmation_cancelled",
            entity_type="order_confirmation",
            entity_id=str(conf.id),
            event_metadata={},
        )
    )
    session.commit()
    return {"confirmation_id": str(conf.id), "status": "cancelled"}


def place_order(
    session: Session,
    user: User,
    settings: Settings,
    *,
    confirmation_id: uuid.UUID,
    idempotency_key: str,
    delivery_address: str | None = None,
) -> tuple[OrderResponse, bool]:
    """Atomically place an order from a valid, explicitly confirmed, single-use confirmation.

    Returns (OrderResponse, created_new) where created_new=False indicates idempotent replay.
    """
    existing_idem = session.execute(
        select(Order).where(Order.user_id == user.id, Order.idempotency_key == idempotency_key)
    ).scalar_one_or_none()
    if existing_idem is not None:
        return _serialize_order(session, existing_idem), False

    conf = _fetch_owned_confirmation(session, user, confirmation_id, for_update=True)
    now = _utcnow()

    if conf.status == "consumed":
        # A concurrent retry with the same key may have waited on the row lock; replay its order.
        replay = session.execute(
            select(Order).where(Order.user_id == user.id, Order.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if replay is not None:
            return _serialize_order(session, replay), False
        raise AppError(
            status_code=409,
            code="CONFIRMATION_ALREADY_USED",
            message="This confirmation ID has already been used.",
        )
    if conf.status == "cancelled":
        raise AppError(
            status_code=409,
            code="CONFIRMATION_INVALIDATED",
            message="This confirmation ID is no longer valid. Please preview your order again.",
        )
    _check_not_expired(session, conf, now)

    if conf.status == "pending":
        raise AppError(
            status_code=409,
            code="EXPLICIT_CONFIRMATION_REQUIRED",
            message="Previewing an order does not confirm it. Explicitly confirm before placing the order.",
        )
    if conf.status == "primary_confirmed" and conf.requires_high_value_confirm:
        raise AppError(
            status_code=409,
            code="HIGH_VALUE_CONFIRMATION_REQUIRED",
            message="Orders exceeding ₹2,000 require an additional explicit confirmation before placement.",
            details={
                "total_inr": str(paise_to_inr_decimal(int(conf.total_paise))),
                "threshold_inr": str(paise_to_inr_decimal(settings.high_value_threshold_paise)),
            },
        )
    if conf.status != "ready":
        raise AppError(
            status_code=409,
            code="INVALID_CONFIRMATION_STATE",
            message=f"Confirmation is not ready for placement (status='{conf.status}').",
        )

    cart, rest, live_items, _max_prep, _policy, profile = _verify_confirmation_matches_live_state(
        session, user, conf, settings
    )

    resolved_address = delivery_address or profile.delivery_address
    if not resolved_address or not resolved_address.strip():
        raise AppError(
            status_code=422,
            code="DELIVERY_ADDRESS_REQUIRED",
            message="Provide a delivery_address or save an address in your profile before placing an order.",
        )

    # Atomic compare-and-swap transition guards against concurrent duplicate requests on all DB backends.
    cas_result = session.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.id == conf.id,
            OrderConfirmation.user_id == user.id,
            OrderConfirmation.status == "ready",
            OrderConfirmation.consumed_at.is_(None),
        )
        .values(status="consumed", consumed_at=now)
    )
    if cas_result.rowcount != 1:
        session.rollback()
        raise AppError(
            status_code=409,
            code="CONFIRMATION_ALREADY_USED",
            message="This confirmation ID has already been consumed by another request.",
        )

    order = Order(
        id=uuid.uuid4(),
        order_number=_generate_order_number(),
        user_id=user.id,
        restaurant_id=rest.id,
        confirmation_id=conf.id,
        idempotency_key=idempotency_key,
        status="placed",
        subtotal_paise=int(conf.subtotal_paise),
        tax_paise=int(conf.tax_paise),
        delivery_fee_paise=int(conf.delivery_fee_paise),
        total_paise=int(conf.total_paise),
        delivery_address=resolved_address.strip(),
        placed_at=now,
    )
    session.add(order)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        # Handle concurrent idempotency-key race cleanly.
        replay = session.execute(
            select(Order).where(Order.user_id == user.id, Order.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if replay is not None:
            return _serialize_order(session, replay), False
        raise AppError(
            status_code=409,
            code="CONFIRMATION_ALREADY_USED",
            message="This confirmation ID has already been used.",
        ) from exc

    for item in live_items:
        session.add(
            OrderItem(
                order_id=order.id,
                dish_id=int(item["dish_id"]),
                dish_name_snapshot=str(item["dish_name"]),
                diet_type_snapshot=str(item["diet_type"]),
                unit_price_paise=int(item["unit_price_paise"]),
                quantity=int(item["quantity"]),
                line_total_paise=int(item["line_total_paise"]),
            )
        )

    # Clear user's cart atomically after successful order creation.
    cart_items = session.execute(select(CartItem).where(CartItem.cart_id == cart.id)).scalars().all()
    for ci in cart_items:
        session.delete(ci)
    cart.restaurant_id = None
    cart.version += 1

    session.add(
        AuditEvent(
            user_id=user.id,
            event_type="order_placed",
            entity_type="order",
            entity_id=str(order.id),
            event_metadata={
                "order_number": order.order_number,
                "confirmation_id": str(conf.id),
                "total_paise": int(order.total_paise),
                "requires_high_value_confirm": bool(conf.requires_high_value_confirm),
            },
        )
    )
    session.commit()
    return _serialize_order(session, order), True


def list_orders(
    session: Session,
    user: User,
    *,
    page: int = 1,
    page_size: int = 20,
) -> OrderListResponse:
    total = int(
        session.execute(select(func.count()).select_from(Order).where(Order.user_id == user.id)).scalar_one() or 0
    )
    offset = (page - 1) * page_size
    orders = (
        session.execute(
            select(Order)
            .where(Order.user_id == user.id)
            .order_by(Order.placed_at.desc())
            .offset(offset)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    _ = math.ceil(total / page_size) if total > 0 else 0
    return OrderListResponse(
        items=[_serialize_order(session, o) for o in orders],
        total=total,
        page=page,
        page_size=page_size,
    )


def get_order_detail(session: Session, user: User, order_id: uuid.UUID) -> OrderResponse:
    order = session.get(Order, order_id)
    if order is None or order.user_id != user.id:
        if order is not None:
            session.add(
                AuditEvent(
                    user_id=user.id,
                    event_type="cross_user_access_denied",
                    entity_type="order",
                    entity_id=str(order_id),
                    event_metadata={"owner_mismatch": True},
                )
            )
            session.commit()
        raise AppError(status_code=404, code="ORDER_NOT_FOUND", message="Order was not found.")
    return _serialize_order(session, order)


def cancel_order(session: Session, user: User, order_id: uuid.UUID) -> OrderResponse:
    order = session.get(Order, order_id)
    if order is None or order.user_id != user.id:
        if order is not None:
            session.add(
                AuditEvent(
                    user_id=user.id,
                    event_type="cross_user_access_denied",
                    entity_type="order",
                    entity_id=str(order_id),
                    event_metadata={"owner_mismatch": True},
                )
            )
            session.commit()
        raise AppError(status_code=404, code="ORDER_NOT_FOUND", message="Order was not found.")

    if order.status != "placed":
        raise AppError(
            status_code=409,
            code="ORDER_NOT_CANCELLABLE",
            message=f"Orders in status '{order.status}' cannot be cancelled.",
        )

    order.status = "cancelled"
    session.add(
        AuditEvent(
            user_id=user.id,
            event_type="order_cancelled",
            entity_type="order",
            entity_id=str(order.id),
            event_metadata={"order_number": order.order_number},
        )
    )
    session.commit()
    return _serialize_order(session, order)
