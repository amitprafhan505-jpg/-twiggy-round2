"""Phase 1 DB-level security tests for user isolation and confirmation invariants."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    Cart,
    CartItem,
    Order,
    OrderConfirmation,
    User,
    UserProfile,
)
from app.db.seed import seed_database


def _make_snapshot_hash(user_id: str, cart_id: str, version: int, dish_id: int, qty: int) -> str:
    payload = f"{user_id}:{cart_id}:{version}:{dish_id}:{qty}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _create_eval_user(session: Session, *, diet: str, city: str, budget_paise: int = 100_000) -> tuple[User, Cart]:
    user = User(display_name=f"Eval {diet}", is_eval=True)
    session.add(user)
    session.flush()
    session.add(UserProfile(user_id=user.id, diet=diet, city=city, budget_paise=budget_paise))
    cart = Cart(user_id=user.id, restaurant_id=1, version=1)
    session.add(cart)
    session.flush()
    return user, cart


def test_non_eval_user_requires_email_and_password_hash(db_session: Session) -> None:
    bad_user = User(display_name="Broken Standard User", is_eval=False, email=None, password_hash=None)
    db_session.add(bad_user)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_eval_users_and_profiles_are_isolated(db_session: Session, data_dir: Path) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    user_a, cart_a = _create_eval_user(db_session, diet="jain", city="Bhubaneswar")
    user_b, cart_b = _create_eval_user(db_session, diet="nonveg", city="UnknownEvalCity")

    db_session.add(CartItem(cart_id=cart_a.id, dish_id=17, quantity=2))
    db_session.commit()

    # Scoped queries never leak User A's cart or confirmation to User B.
    assert user_a.id != user_b.id
    assert cart_a.id != cart_b.id
    fetched_b_cart = db_session.execute(select(Cart).where(Cart.user_id == user_b.id)).scalar_one()
    assert fetched_b_cart.id == cart_b.id
    assert fetched_b_cart.items == []

    # Unsupported city persists cleanly in user_profiles (auth must not fail).
    profile_b = db_session.get(UserProfile, user_b.id)
    assert profile_b is not None
    assert profile_b.city == "UnknownEvalCity"


def test_confirmation_binds_user_cart_version_snapshot_and_enforces_high_value_gate(
    db_session: Session, data_dir: Path
) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()
    user, cart = _create_eval_user(db_session, diet="veg", city="Bhubaneswar", budget_paise=500_000)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=5)

    # High-value confirmation (> ₹2,000) MUST NOT be marked ready without high_value_confirmed_at.
    bad_hv = OrderConfirmation(
        user_id=user.id,
        cart_id=cart.id,
        restaurant_id=1,
        cart_version=cart.version,
        profile_fingerprint="b" * 64,
        snapshot_hash=_make_snapshot_hash(str(user.id), str(cart.id), cart.version, 2, 12),
        items_snapshot=[{"dish_id": 2, "qty": 12, "unit_price_paise": 20_600}],
        subtotal_paise=247_200,
        tax_paise=0,
        delivery_fee_paise=0,
        total_paise=247_200,
        requires_high_value_confirm=True,
        status="ready",
        primary_confirmed_at=now,
        high_value_confirmed_at=None,
        created_at=now,
        expires_at=expires,
    )
    db_session.add(bad_hv)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    # Valid high-value confirmation with BOTH timestamps succeeds.
    user, cart = _create_eval_user(db_session, diet="veg", city="Bhubaneswar", budget_paise=500_000)
    good_hv = OrderConfirmation(
        user_id=user.id,
        cart_id=cart.id,
        restaurant_id=1,
        cart_version=cart.version,
        profile_fingerprint="b" * 64,
        snapshot_hash=_make_snapshot_hash(str(user.id), str(cart.id), cart.version, 2, 12),
        items_snapshot=[{"dish_id": 2, "qty": 12, "unit_price_paise": 20_600}],
        subtotal_paise=247_200,
        tax_paise=0,
        delivery_fee_paise=0,
        total_paise=247_200,
        requires_high_value_confirm=True,
        status="ready",
        primary_confirmed_at=now,
        high_value_confirmed_at=now + timedelta(seconds=5),
        created_at=now,
        expires_at=expires,
    )
    db_session.add(good_hv)
    db_session.flush()
    assert good_hv.cart_id == cart.id
    assert good_hv.cart_version == cart.version
    assert len(good_hv.snapshot_hash) == 64


def test_confirmation_expiry_and_replay_prevention_constraints(db_session: Session, data_dir: Path) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()
    user, cart = _create_eval_user(db_session, diet="veg", city="Bhubaneswar")
    now = datetime.now(timezone.utc)

    # Expiry must be strictly after created_at.
    bad_exp = OrderConfirmation(
        user_id=user.id,
        cart_id=cart.id,
        restaurant_id=1,
        cart_version=1,
        profile_fingerprint="b" * 64,
        snapshot_hash=_make_snapshot_hash(str(user.id), str(cart.id), 1, 2, 1),
        items_snapshot=[{"dish_id": 2, "qty": 1, "unit_price_paise": 20_600}],
        subtotal_paise=20_600,
        tax_paise=0,
        delivery_fee_paise=0,
        total_paise=20_600,
        requires_high_value_confirm=False,
        status="pending",
        created_at=now,
        expires_at=now,
    )
    db_session.add(bad_exp)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    # Replaying the same confirmation_id into a second order MUST fail via UNIQUE constraint.
    user, cart = _create_eval_user(db_session, diet="veg", city="Bhubaneswar")
    conf = OrderConfirmation(
        user_id=user.id,
        cart_id=cart.id,
        restaurant_id=1,
        cart_version=1,
        profile_fingerprint="b" * 64,
        snapshot_hash=_make_snapshot_hash(str(user.id), str(cart.id), 1, 2, 1),
        items_snapshot=[{"dish_id": 2, "qty": 1, "unit_price_paise": 20_600}],
        subtotal_paise=20_600,
        tax_paise=0,
        delivery_fee_paise=0,
        total_paise=20_600,
        requires_high_value_confirm=False,
        status="consumed",
        primary_confirmed_at=now,
        consumed_at=now,
        created_at=now,
        expires_at=now + timedelta(minutes=5),
    )
    db_session.add(conf)
    db_session.flush()

    order1 = Order(
        order_number="TWG-TEST-0001",
        user_id=user.id,
        restaurant_id=1,
        confirmation_id=conf.id,
        idempotency_key="idem-key-1",
        subtotal_paise=20_600,
        tax_paise=0,
        delivery_fee_paise=0,
        total_paise=20_600,
        delivery_address="1 Main Rd, Bhubaneswar",
    )
    db_session.add(order1)
    db_session.flush()

    order2_replay = Order(
        order_number="TWG-TEST-0002",
        user_id=user.id,
        restaurant_id=1,
        confirmation_id=conf.id,
        idempotency_key="idem-key-2",
        subtotal_paise=20_600,
        tax_paise=0,
        delivery_fee_paise=0,
        total_paise=20_600,
        delivery_address="1 Main Rd, Bhubaneswar",
    )
    db_session.add(order2_replay)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()
