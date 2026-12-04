"""budget planning: savings target, CBS allocations, alert thresholds, category corrections, alert and estimate
decisions, saved scenarios

Extends customer_budget_preferences only (one row per customer, already protected by the Supabase RLS policies), so
no new table and no new policy. Existing columns and rows are untouched.

Revision ID: d5f2b8c3e1a7
Revises: c4e8a1d2f6b9
Create Date: 2026-11-29 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d5f2b8c3e1a7"
down_revision: Union[str, Sequence[str], None] = "c4e8a1d2f6b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

T = "customer_budget_preferences"


def upgrade() -> None:
    op.add_column(T, sa.Column("savings_target", sa.Numeric(12, 2)))
    op.add_column(T, sa.Column("allocations", sa.JSON(), nullable=False, server_default="{}"))          # {CBS category: amount}
    op.add_column(T, sa.Column("alert_thresholds", sa.JSON(), nullable=False, server_default="[70, 90, 100]"))
    op.add_column(T, sa.Column("category_overrides", sa.JSON(), nullable=False, server_default="{}"))   # {txn key: category}
    op.add_column(T, sa.Column("acknowledged_alerts", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column(T, sa.Column("estimate_decisions", sa.JSON(), nullable=False, server_default="{}"))   # {key: {decision, amount}}
    op.add_column(T, sa.Column("saved_scenarios", sa.JSON(), nullable=False, server_default="[]"))
    op.create_check_constraint("ck_budget_pref_savings", T, "savings_target IS NULL OR savings_target >= 0")


def downgrade() -> None:
    op.drop_constraint("ck_budget_pref_savings", T)
    for c in ("saved_scenarios", "estimate_decisions", "acknowledged_alerts", "category_overrides", "alert_thresholds",
              "allocations", "savings_target"):
        op.drop_column(T, c)
