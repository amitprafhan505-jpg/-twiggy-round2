"""Add profile_fingerprint binding column to order_confirmations.

Revision ID: 0002_confirmation_profile_fp
Revises: 0001_initial_schema
Create Date: 2026-12-21
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_confirmation_profile_fp"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "order_confirmations",
        sa.Column("profile_fingerprint", sa.String(length=64), nullable=True),
    )
    op.execute(
        "UPDATE order_confirmations SET profile_fingerprint = repeat('0', 64) "
        "WHERE profile_fingerprint IS NULL"
    )
    op.alter_column("order_confirmations", "profile_fingerprint", nullable=False)
    op.create_check_constraint(
        "ck_order_confirmations_profile_fingerprint_sha256",
        "order_confirmations",
        "length(profile_fingerprint) = 64",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_order_confirmations_profile_fingerprint_sha256",
        "order_confirmations",
        type_="check",
    )
    op.drop_column("order_confirmations", "profile_fingerprint")
