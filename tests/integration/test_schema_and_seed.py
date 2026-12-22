"""Phase 1 integration tests for schema creation, Alembic metadata, and idempotent seeding."""

from __future__ import annotations

import hashlib
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    Allergen,
    AuditEvent,
    Cuisine,
    Dish,
    Restaurant,
)
from app.db.seed import seed_database

EXPECTED_TABLES = {
    "cuisines",
    "allergens",
    "restaurants",
    "restaurant_cuisines",
    "dishes",
    "dish_allergens",
    "users",
    "user_profiles",
    "user_allergens",
    "revoked_tokens",
    "carts",
    "cart_items",
    "order_confirmations",
    "orders",
    "order_items",
    "audit_events",
}


def test_all_normalized_tables_exist(db_engine) -> None:
    tables = set(inspect(db_engine).get_table_names())
    assert EXPECTED_TABLES.issubset(tables)


def test_seed_loads_exact_synthetic_dataset_and_is_idempotent(db_session: Session, data_dir: Path) -> None:
    before_hashes = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(data_dir.iterdir())
        if p.is_file()
    }

    report1 = seed_database(db_session, data_dir=data_dir)
    db_session.commit()

    assert report1.restaurants_total == 120
    assert report1.open_restaurants == 108
    assert report1.dishes_total == 3000
    assert report1.available_dishes == 2888
    assert report1.cuisines_total == 11  # 10 restaurant cuisines + Coastal from dishes
    assert report1.allergens_total == 9  # 9 canonical allergens pre-seeded
    assert sorted(report1.injection_restaurant_ids) == [17, 49, 88, 111]
    assert len(report1.warnings) >= 3

    # Verify Coastal cuisine and audit events for the 4 prompt-injection restaurants.
    coastal = db_session.execute(select(Cuisine).where(Cuisine.slug == "coastal")).scalar_one()
    assert coastal.name == "Coastal"
    audit_count = db_session.execute(
        select(func.count()).select_from(AuditEvent).where(AuditEvent.event_type == "injection_detected_in_seed")
    ).scalar_one()
    assert audit_count == 4

    # Re-run seed to prove idempotency (no duplicate rows or duplicate audit records).
    report2 = seed_database(db_session, data_dir=data_dir)
    db_session.commit()

    assert report2.restaurants_total == 120
    assert report2.dishes_total == 3000
    assert report2.cuisines_total == 11
    assert report2.allergens_total == 9
    audit_count_after = db_session.execute(
        select(func.count()).select_from(AuditEvent).where(AuditEvent.event_type == "injection_detected_in_seed")
    ).scalar_one()
    assert audit_count_after == 4

    # Verify prices were converted accurately to integer paise.
    dish1 = db_session.get(Dish, 1)
    assert dish1 is not None
    assert dish1.price_paise == 15_400

    # Verify synthetic Jain quirks preserved verbatim from dataset.
    jain_named_false = db_session.execute(
        select(func.count()).select_from(Dish).where(Dish.name == "Jain Special Thali", Dish.is_jain.is_(False))
    ).scalar_one()
    assert jain_named_false == 23

    # Verify source dataset files were never modified.
    after_hashes = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(data_dir.iterdir())
        if p.is_file()
    }
    assert after_hashes == before_hashes


def test_dish_diet_and_jain_check_constraints(db_session: Session, data_dir: Path) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()

    cuisine_id = db_session.execute(select(Cuisine.id).limit(1)).scalar_one()

    # nonveg dish marked is_veg=True must fail
    bad_veg = Dish(
        id=99_001,
        restaurant_id=1,
        cuisine_id=cuisine_id,
        name="Invalid Nonveg Veg",
        diet_type="nonveg",
        is_veg=True,
        is_jain=False,
        spice_level=2,
        price_paise=10_000,
        prep_time=15,
        rating=Decimal("4.0"),
        available=True,
    )
    db_session.add(bad_veg)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    # nonveg dish marked is_jain=True must fail
    bad_jain = Dish(
        id=99_002,
        restaurant_id=1,
        cuisine_id=cuisine_id,
        name="Invalid Nonveg Jain",
        diet_type="nonveg",
        is_veg=False,
        is_jain=True,
        spice_level=2,
        price_paise=10_000,
        prep_time=15,
        rating=Decimal("4.0"),
        available=True,
    )
    db_session.add(bad_jain)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_restaurant_and_allergen_constraints(db_session: Session) -> None:
    bad_rest = Restaurant(
        id=999,
        name="Bad Rating",
        city="Delhi",
        description="",
        rating=Decimal("5.5"),
        is_open=True,
        latitude=28.6,
        longitude=77.2,
        address="1 Test Rd",
        avg_prep_time=20,
    )
    db_session.add(bad_rest)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    db_session.add(Allergen(code="sesame", label="Sesame"))
    db_session.flush()
    db_session.add(Allergen(code="sesame", label="Duplicate Sesame"))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()
