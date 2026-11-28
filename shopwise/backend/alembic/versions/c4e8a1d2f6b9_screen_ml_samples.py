"""screen ML samples: opt-in training samples from the customer's own screen recording

Screen-recording feature only. Adds customers.ml_consent (+ timestamp) and screen_ml_samples, one row per saved
shopping action the customer agreed to share (redacted OCR text, optional downscaled screenshot, the detector's
prediction and the customer's later confirmation/correction as the label).

Revision ID: c4e8a1d2f6b9
Revises: b7e2f1c4a9d3
Create Date: 2026-11-28 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c4e8a1d2f6b9"
down_revision: Union[str, Sequence[str], None] = "b7e2f1c4a9d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("customers", sa.Column("ml_consent", sa.String(24), nullable=False, server_default="off"))
    op.add_column("customers", sa.Column("ml_consent_at", sa.DateTime(timezone=True)))
    op.create_check_constraint("ck_customers_ml_consent", "customers", "ml_consent IN ('off','text','text_and_screenshot')")
    op.create_table(
        "screen_ml_samples",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("customer_id", sa.String(32), sa.ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("detection_id", sa.BigInteger(), sa.ForeignKey("screen_detections.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("detector", sa.String(64), nullable=False),
        sa.Column("predicted_action", sa.String(24), nullable=False),
        sa.Column("predicted_activity", sa.String(24), nullable=False),
        sa.Column("detection_confidence", sa.Float()),
        sa.Column("extraction_confidence", sa.Float()),
        sa.Column("predicted", sa.JSON(), nullable=False),
        sa.Column("ocr_lines", sa.JSON(), nullable=False),
        sa.Column("screenshot_jpeg", sa.LargeBinary()),
        sa.Column("screenshot_width", sa.Integer()),
        sa.Column("screenshot_height", sa.Integer()),
        sa.Column("consent_level", sa.String(24), nullable=False),
        sa.Column("label_status", sa.String(16), nullable=False, server_default="unverified"),
        sa.Column("verified_activity", sa.String(24)),
        sa.Column("is_correct", sa.Boolean()),
        sa.Column("verification_source", sa.String(24)),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("label_status IN ('unverified','verified','rejected')", name="ck_screen_ml_samples_label"),
        sa.CheckConstraint("consent_level IN ('text','text_and_screenshot')", name="ck_screen_ml_samples_consent"),
        sa.CheckConstraint("screenshot_jpeg IS NULL OR consent_level = 'text_and_screenshot'", name="ck_screen_ml_samples_shot"),
        sa.CheckConstraint("predicted_action IN ('added_to_cart','removed_from_cart','wishlisted','checkout_started',"
                           "'bought','subscription','payment')", name="ck_screen_ml_samples_action"),
    )
    op.create_index("ix_screen_ml_samples_label", "screen_ml_samples", ["label_status", "predicted_activity"])


def downgrade() -> None:
    op.drop_index("ix_screen_ml_samples_label", table_name="screen_ml_samples")
    op.drop_table("screen_ml_samples")
    op.drop_constraint("ck_customers_ml_consent", "customers", type_="check")
    op.drop_column("customers", "ml_consent_at")
    op.drop_column("customers", "ml_consent")
