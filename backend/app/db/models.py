"""Normalized PostgreSQL 16 ORM schema for Twiggy Commerce.

Key design invariants:
- Monetary values are integer paise (100 paise = ₹1) to avoid float rounding bugs.
- Every user-owned table (profiles, allergens, carts, confirmations, orders) is bound to users.id.
- order_confirmations binds each confirmation ID to user_id, cart_id, cart_version, and snapshot_hash.
- orders.confirmation_id is UNIQUE to guarantee single-use, replay-proof confirmation consumption.
- High-value confirmations (> ₹2,000 / 200,000 paise) enforce both timestamps via CHECK constraint.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

JSONVariant = JSON().with_variant(JSONB(), "postgresql")
BigIntPK = BigInteger().with_variant(Integer(), "sqlite")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# 1. Reference & Catalog Tables
# ---------------------------------------------------------------------------


class Cuisine(Base):
    __tablename__ = "cuisines"

    id: Mapped[int] = mapped_column(SmallInteger().with_variant(Integer(), "sqlite"), primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)


class Allergen(Base):
    __tablename__ = "allergens"

    id: Mapped[int] = mapped_column(SmallInteger().with_variant(Integer(), "sqlite"), primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    label: Mapped[str] = mapped_column(String(64), nullable=False)


class Restaurant(Base):
    __tablename__ = "restaurants"
    __table_args__ = (
        CheckConstraint("rating >= 0.0 AND rating <= 5.0", name="rating_range"),
        CheckConstraint("latitude >= -90.0 AND latitude <= 90.0", name="latitude_range"),
        CheckConstraint("longitude >= -180.0 AND longitude <= 180.0", name="longitude_range"),
        CheckConstraint("avg_prep_time > 0 AND avg_prep_time <= 240", name="avg_prep_time_range"),
        Index("idx_restaurants_city_open", func.lower("city"), "is_open", "rating"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    city: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rating: Mapped[Decimal] = mapped_column(Numeric(2, 1), nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    latitude: Mapped[float] = mapped_column(Float(precision=53), nullable=False)
    longitude: Mapped[float] = mapped_column(Float(precision=53), nullable=False)
    address: Mapped[str] = mapped_column(String(255), nullable=False)
    avg_prep_time: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    cuisine_links: Mapped[list[RestaurantCuisine]] = relationship(
        back_populates="restaurant", cascade="all, delete-orphan"
    )
    dishes: Mapped[list[Dish]] = relationship(back_populates="restaurant", cascade="all, delete-orphan")


class RestaurantCuisine(Base):
    __tablename__ = "restaurant_cuisines"
    __table_args__ = (Index("idx_restaurant_cuisines_cuisine", "cuisine_id", "restaurant_id"),)

    restaurant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), primary_key=True
    )
    cuisine_id: Mapped[int] = mapped_column(
        SmallInteger().with_variant(Integer(), "sqlite"),
        ForeignKey("cuisines.id", ondelete="RESTRICT"),
        primary_key=True,
    )

    restaurant: Mapped[Restaurant] = relationship(back_populates="cuisine_links")
    cuisine: Mapped[Cuisine] = relationship()


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (
        CheckConstraint("diet_type IN ('veg', 'jain', 'eggetarian', 'nonveg')", name="diet_type_valid"),
        CheckConstraint("spice_level BETWEEN 1 AND 5", name="spice_level_range"),
        CheckConstraint("price_paise > 0", name="price_positive"),
        CheckConstraint("prep_time > 0 AND prep_time <= 240", name="prep_time_range"),
        CheckConstraint("rating >= 0.0 AND rating <= 5.0", name="rating_range"),
        CheckConstraint(
            "(diet_type IN ('veg', 'jain') AND is_veg = TRUE) "
            "OR (diet_type IN ('eggetarian', 'nonveg') AND is_veg = FALSE)",
            name="veg_consistency",
        ),
        CheckConstraint(
            "is_jain = FALSE OR (is_veg = TRUE AND diet_type IN ('veg', 'jain'))",
            name="jain_requires_veg",
        ),
        UniqueConstraint("restaurant_id", "name", name="uq_dish_per_restaurant"),
        Index("idx_dishes_rest_avail", "restaurant_id", "available", "diet_type", "is_jain"),
        Index("idx_dishes_filter", "available", "diet_type", "is_jain", "price_paise", "rating"),
        Index("idx_dishes_cuisine", "cuisine_id", "available"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    restaurant_id: Mapped[int] = mapped_column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False)
    cuisine_id: Mapped[int] = mapped_column(
        SmallInteger().with_variant(Integer(), "sqlite"),
        ForeignKey("cuisines.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    diet_type: Mapped[str] = mapped_column(String(16), nullable=False)
    is_veg: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_jain: Mapped[bool] = mapped_column(Boolean, nullable=False)
    spice_level: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    prep_time: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    rating: Mapped[Decimal] = mapped_column(Numeric(2, 1), nullable=False)
    available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")
    cuisine: Mapped[Cuisine] = relationship()
    allergen_links: Mapped[list[DishAllergen]] = relationship(back_populates="dish", cascade="all, delete-orphan")


class DishAllergen(Base):
    __tablename__ = "dish_allergens"
    __table_args__ = (Index("idx_dish_allergens_allergen", "allergen_id", "dish_id"),)

    dish_id: Mapped[int] = mapped_column(Integer, ForeignKey("dishes.id", ondelete="CASCADE"), primary_key=True)
    allergen_id: Mapped[int] = mapped_column(
        SmallInteger().with_variant(Integer(), "sqlite"),
        ForeignKey("allergens.id", ondelete="RESTRICT"),
        primary_key=True,
    )

    dish: Mapped[Dish] = relationship(back_populates="allergen_links")
    allergen: Mapped[Allergen] = relationship()


# ---------------------------------------------------------------------------
# 2. Identity, Auth & Per-User Dietary Profile
# ---------------------------------------------------------------------------


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "is_eval = TRUE OR (email IS NOT NULL AND password_hash IS NOT NULL)",
            name="non_eval_credentials",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    is_eval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    profile: Mapped[UserProfile | None] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    allergen_links: Mapped[list[UserAllergen]] = relationship(back_populates="user", cascade="all, delete-orphan")
    cart: Mapped[Cart | None] = relationship(back_populates="user", uselist=False, cascade="all, delete-orphan")


class UserProfile(Base):
    __tablename__ = "user_profiles"
    __table_args__ = (
        CheckConstraint("diet IN ('veg', 'jain', 'eggetarian', 'nonveg')", name="diet_valid"),
        CheckConstraint("length(trim(city)) > 0", name="city_non_empty"),
        CheckConstraint("budget_paise > 0 AND budget_paise <= 10000000", name="budget_range"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    diet: Mapped[str] = mapped_column(String(16), nullable=False)
    city: Mapped[str] = mapped_column(String(80), nullable=False)
    budget_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    delivery_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    user: Mapped[User] = relationship(back_populates="profile")


class UserAllergen(Base):
    __tablename__ = "user_allergens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    allergen_id: Mapped[int] = mapped_column(
        SmallInteger().with_variant(Integer(), "sqlite"),
        ForeignKey("allergens.id", ondelete="RESTRICT"),
        primary_key=True,
    )

    user: Mapped[User] = relationship(back_populates="allergen_links")
    allergen: Mapped[Allergen] = relationship()


class RevokedToken(Base):
    __tablename__ = "revoked_tokens"
    __table_args__ = (Index("idx_revoked_tokens_exp", "expires_at"),)

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


# ---------------------------------------------------------------------------
# 3. Single-Restaurant Active Cart (User-Isolated)
# ---------------------------------------------------------------------------


class Cart(Base):
    __tablename__ = "carts"
    __table_args__ = (CheckConstraint("version >= 1", name="version_positive"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    restaurant_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("restaurants.id", ondelete="SET NULL"), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    user: Mapped[User] = relationship(back_populates="cart")
    items: Mapped[list[CartItem]] = relationship(back_populates="cart", cascade="all, delete-orphan")


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        CheckConstraint("quantity >= 1 AND quantity <= 50", name="quantity_range"),
        UniqueConstraint("cart_id", "dish_id", name="uq_cart_dish"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cart_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("carts.id", ondelete="CASCADE"), nullable=False
    )
    dish_id: Mapped[int] = mapped_column(Integer, ForeignKey("dishes.id", ondelete="CASCADE"), nullable=False)
    quantity: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    cart: Mapped[Cart] = relationship(back_populates="items")
    dish: Mapped[Dish] = relationship()


# ---------------------------------------------------------------------------
# 4. Order Confirmations (User/Cart/Version/Content-Bound, Expiring, Replay-Proof)
# ---------------------------------------------------------------------------


class OrderConfirmation(Base):
    __tablename__ = "order_confirmations"
    __table_args__ = (
        CheckConstraint("cart_version >= 1", name="cart_version_positive"),
        CheckConstraint("length(profile_fingerprint) = 64", name="profile_fingerprint_sha256"),
        CheckConstraint("length(snapshot_hash) = 64", name="snapshot_hash_sha256"),
        CheckConstraint("subtotal_paise > 0", name="subtotal_positive"),
        CheckConstraint("tax_paise >= 0", name="tax_non_negative"),
        CheckConstraint("delivery_fee_paise >= 0", name="delivery_fee_non_negative"),
        CheckConstraint("total_paise = subtotal_paise + tax_paise + delivery_fee_paise", name="total_matches_parts"),
        CheckConstraint("total_paise > 0", name="total_positive"),
        CheckConstraint(
            "status IN ('pending', 'primary_confirmed', 'ready', 'consumed', 'expired', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint(
            "status NOT IN ('ready', 'consumed') OR ("
            "primary_confirmed_at IS NOT NULL "
            "AND (requires_high_value_confirm = FALSE OR high_value_confirmed_at IS NOT NULL)"
            ")",
            name="high_value_gate",
        ),
        CheckConstraint("status <> 'consumed' OR consumed_at IS NOT NULL", name="consumed_has_timestamp"),
        CheckConstraint("expires_at > created_at", name="expiry_after_create"),
        Index("idx_confirmations_user_status", "user_id", "status", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    cart_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("carts.id", ondelete="RESTRICT"), nullable=False
    )
    restaurant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=False
    )
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False)
    profile_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    items_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(JSONVariant, nullable=False)
    subtotal_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tax_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    delivery_fee_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    requires_high_value_confirm: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    primary_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    high_value_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


# ---------------------------------------------------------------------------
# 5. Orders & Immutable Order Items
# ---------------------------------------------------------------------------


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('placed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint("subtotal_paise > 0", name="subtotal_positive"),
        CheckConstraint("tax_paise >= 0", name="tax_non_negative"),
        CheckConstraint("delivery_fee_paise >= 0", name="delivery_fee_non_negative"),
        CheckConstraint("total_paise = subtotal_paise + tax_paise + delivery_fee_paise", name="total_matches_parts"),
        UniqueConstraint("user_id", "idempotency_key", name="uq_user_idempotency"),
        Index("idx_orders_user_placed", "user_id", "placed_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_number: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    restaurant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=False
    )
    confirmation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("order_confirmations.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="placed")
    subtotal_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tax_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    delivery_fee_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    delivery_address: Mapped[str] = mapped_column(String(255), nullable=False)
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    items: Mapped[list[OrderItem]] = relationship(back_populates="order", cascade="all, delete-orphan")


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("unit_price_paise > 0", name="unit_price_positive"),
        CheckConstraint("quantity >= 1 AND quantity <= 50", name="quantity_range"),
        CheckConstraint("line_total_paise = unit_price_paise * quantity", name="line_total_matches"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    dish_id: Mapped[int] = mapped_column(Integer, ForeignKey("dishes.id", ondelete="RESTRICT"), nullable=False)
    dish_name_snapshot: Mapped[str] = mapped_column(String(160), nullable=False)
    diet_type_snapshot: Mapped[str] = mapped_column(String(16), nullable=False)
    unit_price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    line_total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)

    order: Mapped[Order] = relationship(back_populates="items")


# ---------------------------------------------------------------------------
# 6. Security & Compliance Audit Log
# ---------------------------------------------------------------------------


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("idx_audit_events_user_time", "user_id", "created_at"),
        Index("idx_audit_events_type_time", "event_type", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    event_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSONVariant, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
