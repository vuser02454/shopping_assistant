"""screen activity: more actions, confirmation state, payment ledger, recurring expenses

Screen-recording feature only. Extends screen_detections (the activity log) and adds two screen-only tables:
screen_transactions (money that actually moved, with confirmation/refund status) and recurring_expenses
(subscriptions/regular payments found in that ledger). Shop tables are not touched.

Revision ID: b7e2f1c4a9d3
Revises: 99eeddc2b0b1
Create Date: 2026-11-28 05:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b7e2f1c4a9d3"
down_revision: Union[str, Sequence[str], None] = "99eeddc2b0b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ACTIONS = ("viewed", "added_to_cart", "removed_from_cart", "wishlisted", "checkout_started", "bought", "subscription", "payment")


def upgrade() -> None:
    # ---- activity log: new actions + confirmation state + richer extraction (existing rows stay "confirmed")
    op.drop_constraint("ck_screen_detections_action", "screen_detections", type_="check")
    op.alter_column("screen_detections", "action", type_=sa.String(24))
    op.create_check_constraint("ck_screen_detections_action", "screen_detections",
                               "action IN (" + ",".join(f"'{a}'" for a in ACTIONS) + ")")
    op.add_column("screen_detections", sa.Column("status", sa.String(24), nullable=False, server_default="confirmed"))
    op.create_check_constraint("ck_screen_detections_status", "screen_detections",
                               "status IN ('recorded','pending_confirmation','confirmed','rejected')")
    op.add_column("screen_detections", sa.Column("merchant", sa.String(120)))
    op.add_column("screen_detections", sa.Column("brand", sa.String(80)))
    op.add_column("screen_detections", sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"))
    op.create_check_constraint("ck_screen_detections_quantity", "screen_detections", "quantity BETWEEN 1 AND 99")
    op.add_column("screen_detections", sa.Column("product_url", sa.String(500)))
    op.add_column("screen_detections", sa.Column("order_reference", sa.String(64)))
    op.add_column("screen_detections", sa.Column("detection_confidence", sa.Float()))
    op.add_column("screen_detections", sa.Column("extraction_confidence", sa.Float()))
    op.add_column("screen_detections", sa.Column("source", sa.String(24), nullable=False, server_default="user"))
    op.create_check_constraint("ck_screen_detections_source", "screen_detections",
                               "source IN ('user','desktop_ocr','browser_ocr')")
    op.add_column("screen_detections", sa.Column("resolved_at", sa.DateTime(timezone=True)))
    op.create_index("ix_screen_detections_customer_created", "screen_detections", ["customer_id", "created_at"])
    op.create_index("ix_screen_detections_customer_action", "screen_detections", ["customer_id", "action"])

    # ---- ledger: money that moved (only 'confirmed' counts as spending)
    op.create_table(
        "screen_transactions",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("customer_id", sa.String(32), sa.ForeignKey("customers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("detection_id", sa.BigInteger(), sa.ForeignKey("screen_detections.id", ondelete="SET NULL")),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("merchant", sa.String(120), nullable=False),
        sa.Column("description", sa.String(200), nullable=False),
        sa.Column("category", sa.String(60)),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default="INR"),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("confirmation_source", sa.String(32)),
        sa.Column("confidence", sa.Float()),
        sa.Column("order_reference", sa.String(64)),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("kind IN ('purchase','subscription','payment')", name="ck_screen_tx_kind"),
        sa.CheckConstraint("status IN ('pending_confirmation','confirmed','cancelled','refunded')", name="ck_screen_tx_status"),
        sa.CheckConstraint("amount > 0", name="ck_screen_tx_amount"),
        sa.CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_screen_tx_quantity"),
    )
    op.create_index("ix_screen_tx_customer_time", "screen_transactions", ["customer_id", "occurred_at"])
    op.create_index("ix_screen_tx_customer_merchant", "screen_transactions", ["customer_id", "merchant"])
    # One order reference per merchant is one transaction, however often the receipt is on screen.
    op.create_index("uq_screen_tx_order", "screen_transactions", ["customer_id", "merchant", "order_reference"], unique=True,
                    postgresql_where=sa.text("order_reference IS NOT NULL"))

    # ---- recurring payments found in the ledger; the customer's decision survives recomputation
    op.create_table(
        "recurring_expenses",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("customer_id", sa.String(32), sa.ForeignKey("customers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("group_key", sa.String(200), nullable=False),
        sa.Column("merchant", sa.String(120), nullable=False),
        sa.Column("expense_name", sa.String(200), nullable=False),
        sa.Column("category", sa.String(60)),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("billing_interval", sa.String(16), nullable=False),
        sa.Column("interval_days", sa.Float(), nullable=False),
        sa.Column("estimated_next_payment", sa.Date()),
        sa.Column("last_payment_date", sa.Date(), nullable=False),
        sa.Column("occurrence_count", sa.Integer(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("detection_status", sa.String(16), nullable=False),
        sa.Column("user_decision", sa.String(16)),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("billing_interval IN ('weekly','monthly','quarterly','half_yearly','yearly','custom')",
                           name="ck_recurring_exp_interval"),
        sa.CheckConstraint("detection_status IN ('possible','likely')", name="ck_recurring_exp_status"),
        sa.CheckConstraint("user_decision IS NULL OR user_decision IN ('confirmed','dismissed')", name="ck_recurring_exp_decision"),
        sa.UniqueConstraint("customer_id", "group_key", "currency", name="uq_recurring_exp_group"),
    )
    op.create_index("ix_recurring_exp_customer", "recurring_expenses", ["customer_id"])


def downgrade() -> None:
    op.drop_table("recurring_expenses")
    op.drop_table("screen_transactions")
    op.drop_index("ix_screen_detections_customer_action", "screen_detections")
    op.drop_index("ix_screen_detections_customer_created", "screen_detections")
    for c in ("ck_screen_detections_source", "ck_screen_detections_quantity", "ck_screen_detections_status"):
        op.drop_constraint(c, "screen_detections", type_="check")
    for col in ("resolved_at", "source", "extraction_confidence", "detection_confidence", "order_reference", "product_url",
                "quantity", "brand", "merchant", "status"):
        op.drop_column("screen_detections", col)
    op.execute("DELETE FROM screen_detections WHERE action NOT IN ('viewed','added_to_cart','bought')")
    op.drop_constraint("ck_screen_detections_action", "screen_detections", type_="check")
    op.alter_column("screen_detections", "action", type_=sa.String(16))
    op.create_check_constraint("ck_screen_detections_action", "screen_detections", "action IN ('viewed','added_to_cart','bought')")
