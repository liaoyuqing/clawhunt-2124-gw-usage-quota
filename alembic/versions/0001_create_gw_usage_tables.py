"""建 gw_usage_daily 与 gw_feature_quotas 两张表。

Revision ID: 0001_gw_usage_tables
Revises:
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001_gw_usage_tables"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "gw_usage_daily",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("feature_code", sa.String(length=64), nullable=False),
        sa.Column("model_id", sa.String(length=64), nullable=False),
        sa.Column("stat_date", sa.Date(), nullable=False),
        sa.Column("calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("success_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("prompt_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("cost_fen", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_gw_usage_daily_scope",
        "gw_usage_daily",
        ["org_id", "site_id", "feature_code", "model_id", "stat_date"],
        unique=False,
    )
    op.create_table(
        "gw_feature_quotas",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("feature_code", sa.String(length=64), nullable=False),
        sa.Column("period_type", sa.String(length=16), nullable=False, server_default="daily"),
        sa.Column("limit_calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("limit_cost_fen", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("reset_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_gw_feature_quotas_scope",
        "gw_feature_quotas",
        ["org_id", "site_id", "feature_code"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_gw_feature_quotas_scope", table_name="gw_feature_quotas")
    op.drop_table("gw_feature_quotas")
    op.drop_index("ix_gw_usage_daily_scope", table_name="gw_usage_daily")
    op.drop_table("gw_usage_daily")