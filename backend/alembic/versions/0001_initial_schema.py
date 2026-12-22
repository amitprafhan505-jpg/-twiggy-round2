"""Initial normalized Twiggy schema for PostgreSQL 16.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-21
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    op.create_table(
        "cuisines",
        sa.Column("id", sa.SmallInteger(), autoincrement=True, nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_cuisines"),
        sa.UniqueConstraint("slug", name="uq_cuisines_slug"),
        sa.UniqueConstraint("name", name="uq_cuisines_name"),
    )

    op.create_table(
        "allergens",
        sa.Column("id", sa.SmallInteger(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_allergens"),
        sa.UniqueConstraint("code", name="uq_allergens_code"),
    )

    op.create_table(
        "restaurants",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("city", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("rating", sa.Numeric(precision=2, scale=1), nullable=False),
        sa.Column("is_open", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("latitude", sa.Double(), nullable=False),
        sa.Column("longitude", sa.Double(), nullable=False),
        sa.Column("address", sa.String(length=255), nullable=False),
        sa.Column("avg_prep_time", sa.SmallInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("rating >= 0.0 AND rating <= 5.0", name="ck_restaurants_rating_range"),
        sa.CheckConstraint("latitude >= -90.0 AND latitude <= 90.0", name="ck_restaurants_latitude_range"),
        sa.CheckConstraint("longitude >= -180.0 AND longitude <= 180.0", name="ck_restaurants_longitude_range"),
        sa.CheckConstraint("avg_prep_time > 0 AND avg_prep_time <= 240", name="ck_restaurants_avg_prep_time_range"),
        sa.PrimaryKeyConstraint("id", name="pk_restaurants"),
    )
    op.create_index(
        "idx_restaurants_city_open",
        "restaurants",
        [sa.text("lower(city)"), "is_open", sa.text("rating DESC")],
        unique=False,
    )

    op.create_table(
        "restaurant_cuisines",
        sa.Column("restaurant_id", sa.Integer(), nullable=False),
        sa.Column("cuisine_id", sa.SmallInteger(), nullable=False),
        sa.ForeignKeyConstraint(["cuisine_id"], ["cuisines.id"], name="fk_restaurant_cuisines_cuisine_id_cuisines", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], name="fk_restaurant_cuisines_restaurant_id_restaurants", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("restaurant_id", "cuisine_id", name="pk_restaurant_cuisines"),
    )
    op.create_index("idx_restaurant_cuisines_cuisine", "restaurant_cuisines", ["cuisine_id", "restaurant_id"], unique=False)

    op.create_table(
        "dishes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("restaurant_id", sa.Integer(), nullable=False),
        sa.Column("cuisine_id", sa.SmallInteger(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("diet_type", sa.String(length=16), nullable=False),
        sa.Column("is_veg", sa.Boolean(), nullable=False),
        sa.Column("is_jain", sa.Boolean(), nullable=False),
        sa.Column("spice_level", sa.SmallInteger(), nullable=False),
        sa.Column("price_paise", sa.Integer(), nullable=False),
        sa.Column("prep_time", sa.SmallInteger(), nullable=False),
        sa.Column("rating", sa.Numeric(precision=2, scale=1), nullable=False),
        sa.Column("available", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("diet_type IN ('veg', 'jain', 'eggetarian', 'nonveg')", name="ck_dishes_diet_type_valid"),
        sa.CheckConstraint("spice_level BETWEEN 1 AND 5", name="ck_dishes_spice_level_range"),
        sa.CheckConstraint("price_paise > 0", name="ck_dishes_price_positive"),
        sa.CheckConstraint("prep_time > 0 AND prep_time <= 240", name="ck_dishes_prep_time_range"),
        sa.CheckConstraint("rating >= 0.0 AND rating <= 5.0", name="ck_dishes_rating_range"),
        sa.CheckConstraint(
            "(diet_type IN ('veg', 'jain') AND is_veg = TRUE) "
            "OR (diet_type IN ('eggetarian', 'nonveg') AND is_veg = FALSE)",
            name="ck_dishes_veg_consistency",
        ),
        sa.CheckConstraint(
            "is_jain = FALSE OR (is_veg = TRUE AND diet_type IN ('veg', 'jain'))",
            name="ck_dishes_jain_requires_veg",
        ),
        sa.ForeignKeyConstraint(["cuisine_id"], ["cuisines.id"], name="fk_dishes_cuisine_id_cuisines", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], name="fk_dishes_restaurant_id_restaurants", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_dishes"),
        sa.UniqueConstraint("restaurant_id", "name", name="uq_dish_per_restaurant"),
    )
    op.create_index("idx_dishes_rest_avail", "dishes", ["restaurant_id", "available", "diet_type", "is_jain"], unique=False)
    op.create_index("idx_dishes_filter", "dishes", ["available", "diet_type", "is_jain", "price_paise", sa.text("rating DESC")], unique=False)
    op.create_index("idx_dishes_cuisine", "dishes", ["cuisine_id", "available"], unique=False)

    op.create_table(
        "dish_allergens",
        sa.Column("dish_id", sa.Integer(), nullable=False),
        sa.Column("allergen_id", sa.SmallInteger(), nullable=False),
        sa.ForeignKeyConstraint(["allergen_id"], ["allergens.id"], name="fk_dish_allergens_allergen_id_allergens", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["dish_id"], ["dishes.id"], name="fk_dish_allergens_dish_id_dishes", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("dish_id", "allergen_id", name="pk_dish_allergens"),
    )
    op.create_index("idx_dish_allergens_allergen", "dish_allergens", ["allergen_id", "dish_id"], unique=False)

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("is_eval", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "is_eval = TRUE OR (email IS NOT NULL AND password_hash IS NOT NULL)",
            name="ck_users_non_eval_credentials",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    op.create_table(
        "user_profiles",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("diet", sa.String(length=16), nullable=False),
        sa.Column("city", sa.String(length=80), nullable=False),
        sa.Column("budget_paise", sa.Integer(), nullable=False),
        sa.Column("delivery_address", sa.String(length=255), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("diet IN ('veg', 'jain', 'eggetarian', 'nonveg')", name="ck_user_profiles_diet_valid"),
        sa.CheckConstraint("length(trim(city)) > 0", name="ck_user_profiles_city_non_empty"),
        sa.CheckConstraint("budget_paise > 0 AND budget_paise <= 10000000", name="ck_user_profiles_budget_range"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_user_profiles_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", name="pk_user_profiles"),
    )

    op.create_table(
        "user_allergens",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("allergen_id", sa.SmallInteger(), nullable=False),
        sa.ForeignKeyConstraint(["allergen_id"], ["allergens.id"], name="fk_user_allergens_allergen_id_allergens", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_user_allergens_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "allergen_id", name="pk_user_allergens"),
    )

    op.create_table(
        "revoked_tokens",
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_revoked_tokens_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("jti", name="pk_revoked_tokens"),
    )
    op.create_index("idx_revoked_tokens_exp", "revoked_tokens", ["expires_at"], unique=False)

    op.create_table(
        "carts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("restaurant_id", sa.Integer(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("version >= 1", name="ck_carts_version_positive"),
        sa.ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], name="fk_carts_restaurant_id_restaurants", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_carts_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_carts"),
        sa.UniqueConstraint("user_id", name="uq_carts_user_id"),
    )

    op.create_table(
        "cart_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("cart_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("dish_id", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("quantity >= 1 AND quantity <= 50", name="ck_cart_items_quantity_range"),
        sa.ForeignKeyConstraint(["cart_id"], ["carts.id"], name="fk_cart_items_cart_id_carts", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["dish_id"], ["dishes.id"], name="fk_cart_items_dish_id_dishes", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_cart_items"),
        sa.UniqueConstraint("cart_id", "dish_id", name="uq_cart_dish"),
    )

    op.create_table(
        "order_confirmations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cart_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("restaurant_id", sa.Integer(), nullable=False),
        sa.Column("cart_version", sa.Integer(), nullable=False),
        sa.Column("snapshot_hash", sa.String(length=64), nullable=False),
        sa.Column("items_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("subtotal_paise", sa.BigInteger(), nullable=False),
        sa.Column("tax_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("delivery_fee_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total_paise", sa.BigInteger(), nullable=False),
        sa.Column("requires_high_value_confirm", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("primary_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("high_value_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("cart_version >= 1", name="ck_order_confirmations_cart_version_positive"),
        sa.CheckConstraint("length(snapshot_hash) = 64", name="ck_order_confirmations_snapshot_hash_sha256"),
        sa.CheckConstraint("subtotal_paise > 0", name="ck_order_confirmations_subtotal_positive"),
        sa.CheckConstraint("tax_paise >= 0", name="ck_order_confirmations_tax_non_negative"),
        sa.CheckConstraint("delivery_fee_paise >= 0", name="ck_order_confirmations_delivery_fee_non_negative"),
        sa.CheckConstraint("total_paise = subtotal_paise + tax_paise + delivery_fee_paise", name="ck_order_confirmations_total_matches_parts"),
        sa.CheckConstraint("total_paise > 0", name="ck_order_confirmations_total_positive"),
        sa.CheckConstraint(
            "status IN ('pending', 'primary_confirmed', 'ready', 'consumed', 'expired', 'cancelled')",
            name="ck_order_confirmations_status_valid",
        ),
        sa.CheckConstraint(
            "status NOT IN ('ready', 'consumed') OR ("
            "primary_confirmed_at IS NOT NULL "
            "AND (requires_high_value_confirm = FALSE OR high_value_confirmed_at IS NOT NULL)"
            ")",
            name="ck_order_confirmations_high_value_gate",
        ),
        sa.CheckConstraint("status <> 'consumed' OR consumed_at IS NOT NULL", name="ck_order_confirmations_consumed_has_timestamp"),
        sa.CheckConstraint("expires_at > created_at", name="ck_order_confirmations_expiry_after_create"),
        sa.ForeignKeyConstraint(["cart_id"], ["carts.id"], name="fk_order_confirmations_cart_id_carts", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], name="fk_order_confirmations_restaurant_id_restaurants", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_order_confirmations_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_order_confirmations"),
    )
    op.create_index("idx_confirmations_user_status", "order_confirmations", ["user_id", "status", "expires_at"], unique=False)

    op.create_table(
        "orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("order_number", sa.String(length=32), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("restaurant_id", sa.Integer(), nullable=False),
        sa.Column("confirmation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="placed"),
        sa.Column("subtotal_paise", sa.BigInteger(), nullable=False),
        sa.Column("tax_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("delivery_fee_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total_paise", sa.BigInteger(), nullable=False),
        sa.Column("delivery_address", sa.String(length=255), nullable=False),
        sa.Column("placed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "status IN ('placed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')",
            name="ck_orders_status_valid",
        ),
        sa.CheckConstraint("subtotal_paise > 0", name="ck_orders_subtotal_positive"),
        sa.CheckConstraint("tax_paise >= 0", name="ck_orders_tax_non_negative"),
        sa.CheckConstraint("delivery_fee_paise >= 0", name="ck_orders_delivery_fee_non_negative"),
        sa.CheckConstraint("total_paise = subtotal_paise + tax_paise + delivery_fee_paise", name="ck_orders_total_matches_parts"),
        sa.ForeignKeyConstraint(["confirmation_id"], ["order_confirmations.id"], name="fk_orders_confirmation_id_order_confirmations", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], name="fk_orders_restaurant_id_restaurants", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_orders_user_id_users", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_orders"),
        sa.UniqueConstraint("confirmation_id", name="uq_orders_confirmation_id"),
        sa.UniqueConstraint("order_number", name="uq_orders_order_number"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_user_idempotency"),
    )
    op.create_index("idx_orders_user_placed", "orders", ["user_id", sa.text("placed_at DESC")], unique=False)

    op.create_table(
        "order_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("dish_id", sa.Integer(), nullable=False),
        sa.Column("dish_name_snapshot", sa.String(length=160), nullable=False),
        sa.Column("diet_type_snapshot", sa.String(length=16), nullable=False),
        sa.Column("unit_price_paise", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.Column("line_total_paise", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("unit_price_paise > 0", name="ck_order_items_unit_price_positive"),
        sa.CheckConstraint("quantity >= 1 AND quantity <= 50", name="ck_order_items_quantity_range"),
        sa.CheckConstraint("line_total_paise = unit_price_paise * quantity", name="ck_order_items_line_total_matches"),
        sa.ForeignKeyConstraint(["dish_id"], ["dishes.id"], name="fk_order_items_dish_id_dishes", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name="fk_order_items_order_id_orders", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_order_items"),
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=40), nullable=True),
        sa.Column("entity_id", sa.String(length=64), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_audit_events_user_id_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_audit_events"),
    )
    op.create_index("idx_audit_events_user_time", "audit_events", ["user_id", sa.text("created_at DESC")], unique=False)
    op.create_index("idx_audit_events_type_time", "audit_events", ["event_type", sa.text("created_at DESC")], unique=False)


def downgrade() -> None:
    op.drop_table("audit_events")
    op.drop_table("order_items")
    op.drop_table("orders")
    op.drop_table("order_confirmations")
    op.drop_table("cart_items")
    op.drop_table("carts")
    op.drop_table("revoked_tokens")
    op.drop_table("user_allergens")
    op.drop_table("user_profiles")
    op.drop_table("users")
    op.drop_table("dish_allergens")
    op.drop_table("dishes")
    op.drop_table("restaurant_cuisines")
    op.drop_table("restaurants")
    op.drop_table("allergens")
    op.drop_table("cuisines")
