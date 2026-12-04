"""ShopWise AI database schema.

Actual purchases (`purchase_history`) are stored separately from predictions
(`budget_predictions`, `predicted_shopping_items`) and from browsing activity
(`customer_activity_events`). Every visitor maps to a `customers` row: demo
accounts sign in with a persistent ID, anonymous visitors get an anonymous
customer bound to their session.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

EVENT_TYPES = (
    "view", "search", "category_view", "click", "add_to_cart", "remove_from_cart",
    "wishlist", "purchase", "dwell", "skip", "impression",
)
CLASSIFICATIONS = ("confirmed", "likely", "uncertain", "one_time")
EVENT_TYPE_CHECK = "event_type IN (" + ", ".join(f"'{t}'" for t in EVENT_TYPES) + ")"


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid.uuid4().hex


class ProductCategory(Base):
    __tablename__ = "product_categories"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    group: Mapped[str] = mapped_column(String(64))  # Groceries, Fitness, Electronics, Gaming, Personal Care...
    related: Mapped[list] = mapped_column(JSON, default=list)  # related category slugs


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sku: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    brand: Mapped[str] = mapped_column(String(120))
    category_id: Mapped[int] = mapped_column(ForeignKey("product_categories.id"), index=True)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    unit: Mapped[str] = mapped_column(String(40))
    tags: Mapped[list] = mapped_column(JSON, default=list)
    rating: Mapped[float] = mapped_column(Float)
    rating_count: Mapped[int] = mapped_column(Integer, default=0)
    units_sold: Mapped[int] = mapped_column(Integer, default=0)
    image: Mapped[str] = mapped_column(String(300))
    is_consumable: Mapped[bool] = mapped_column(Boolean, default=False)
    category: Mapped[ProductCategory] = relationship(lazy="joined")
    __table_args__ = (
        CheckConstraint("price >= 0"),
        CheckConstraint("rating >= 0 AND rating <= 5"),
        CheckConstraint("units_sold >= 0"),
    )


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(16))
    display_name: Mapped[str] = mapped_column(String(120), default="Guest")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)  # seeded demo account
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False, index=True)  # traffic simulator
    personalization_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Opt-in: share shopping moments from screen recording as training samples (off | text | text_and_screenshot).
    ml_consent: Mapped[str] = mapped_column(String(24), default="off", server_default="off")
    ml_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        CheckConstraint("kind IN ('registered','anonymous')"),
        CheckConstraint("ml_consent IN ('off','text','text_and_screenshot')", name="ck_customers_ml_consent"),
    )


class CustomerSession(Base):
    __tablename__ = "customer_sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ActivityEvent(Base):
    __tablename__ = "customer_activity_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"))
    session_id: Mapped[str | None] = mapped_column(String(64))
    event_type: Mapped[str] = mapped_column(
        String(24))
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("product_categories.id"))
    query: Mapped[str | None] = mapped_column(String(200))
    dwell_seconds: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str | None] = mapped_column(String(32))  # catalog | search | recommendation | cart
    attributes: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        CheckConstraint(EVENT_TYPE_CHECK),
        Index("ix_events_customer_time", "customer_id", "created_at"),)


class InterestProfile(Base):
    __tablename__ = "customer_interest_profiles"
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), primary_key=True)
    profile: Mapped[dict] = mapped_column(JSON)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CartItem(Base):
    __tablename__ = "cart_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    source: Mapped[str | None] = mapped_column(String(32))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    product: Mapped[Product] = relationship(lazy="joined")
    __table_args__ = (
        CheckConstraint("quantity > 0"),
        UniqueConstraint("customer_id", "product_id"),)


class WishlistItem(Base):
    __tablename__ = "wishlist_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    product: Mapped[Product] = relationship(lazy="joined")
    __table_args__ = (UniqueConstraint("customer_id", "product_id"),)


class Purchase(Base):
    """A completed purchase line. Written by ShopWise checkouts, by purchases made elsewhere that the customer
    confirmed in the screen assistant (source 'screen'), or by labelled seed/simulation data."""

    __tablename__ = "purchase_history"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"))
    order_id: Mapped[str] = mapped_column(String(32), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    purchased_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    source: Mapped[str] = mapped_column(
        String(16), default="checkout"
    )
    product: Mapped[Product] = relationship(lazy="joined")
    __table_args__ = (
        CheckConstraint("quantity > 0"),
        CheckConstraint("unit_price >= 0"),
        CheckConstraint("source IN ('checkout','seed_demo','simulated','screen')"),
        Index("ix_purchases_customer_time", "customer_id", "purchased_at"),)


class RecurringPattern(Base):
    __tablename__ = "recurring_purchase_patterns"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    classification: Mapped[str] = mapped_column(String(16))
    purchase_count: Mapped[int] = mapped_column(Integer)
    median_interval_days: Mapped[float | None] = mapped_column(Float)
    interval_cv: Mapped[float | None] = mapped_column(Float)
    median_quantity: Mapped[float] = mapped_column(Float)
    last_purchased_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_expected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confidence: Mapped[float] = mapped_column(Float)
    evidence: Mapped[dict] = mapped_column(JSON)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    product: Mapped[Product] = relationship(lazy="joined")
    __table_args__ = (UniqueConstraint("customer_id", "product_id"),)


class BudgetPrediction(Base):
    __tablename__ = "budget_predictions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(
        String(16), default="running"
    )
    current_step: Mapped[str | None] = mapped_column(String(64))
    steps: Mapped[list] = mapped_column(JSON, default=list)  # [{key,label,started_at,finished_at,detail}]
    month: Mapped[date] = mapped_column(Date)  # first day of the forecast month
    total_predicted: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    actual_last_month: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    category_totals: Mapped[dict] = mapped_column(JSON, default=dict)
    facts: Mapped[dict] = mapped_column(JSON, default=dict)
    insights: Mapped[list] = mapped_column(JSON, default=list)
    insight_source: Mapped[str | None] = mapped_column(String(16))  # gemini | template
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    items: Mapped[list[PredictedItem]] = relationship(
        back_populates="prediction", cascade="all, delete-orphan", order_by="PredictedItem.id"
    )
    __table_args__ = (
        CheckConstraint("status IN ('running','completed','failed')"),
    )


class PredictedItem(Base):
    __tablename__ = "predicted_shopping_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    prediction_id: Mapped[str] = mapped_column(ForeignKey("budget_predictions.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    classification: Mapped[str] = mapped_column(String(16))
    expected_quantity: Mapped[float] = mapped_column(Float)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    price_source: Mapped[str] = mapped_column(String(16))  # last_paid | catalog | estimate
    estimated_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    expected_dates: Mapped[list] = mapped_column(JSON, default=list)
    confidence: Mapped[float] = mapped_column(Float)
    included: Mapped[bool] = mapped_column(Boolean, default=True)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    savings: Mapped[dict | None] = mapped_column(JSON)
    prediction: Mapped[BudgetPrediction] = relationship(back_populates="items")
    product: Mapped[Product] = relationship(lazy="joined")


class BudgetPreference(Base):
    __tablename__ = "customer_budget_preferences"
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), primary_key=True)
    monthly_budget: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    category_limits: Mapped[dict] = mapped_column(JSON, default=dict)  # {group: amount}
    # Budget planning (engines/budget_intelligence.py). Planned figures only: never actual spending.
    savings_target: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    allocations: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")  # {CBS category: amount}
    alert_thresholds: Mapped[list] = mapped_column(JSON, default=lambda: [70, 90, 100], server_default="[70, 90, 100]")
    category_overrides: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")  # {txn key: CBS category}
    acknowledged_alerts: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    estimate_decisions: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    saved_scenarios: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    __table_args__ = (
        CheckConstraint("monthly_budget >= 0"),
        CheckConstraint("savings_target IS NULL OR savings_target >= 0", name="ck_budget_pref_savings"),
    )


class ShoppingPlan(Base):
    __tablename__ = "shopping_plans"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    prediction_id: Mapped[str | None] = mapped_column(ForeignKey("budget_predictions.id", ondelete="SET NULL"))
    month: Mapped[date] = mapped_column(Date)
    budget: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    items: Mapped[list[ShoppingPlanItem]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="ShoppingPlanItem.id"
    )
    __table_args__ = (UniqueConstraint("customer_id", "month"),)


class ShoppingPlanItem(Base):
    __tablename__ = "shopping_plan_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("shopping_plans.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    name: Mapped[str] = mapped_column(String(200))
    category_group: Mapped[str] = mapped_column(String(64))
    quantity: Mapped[float] = mapped_column(Float)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    price_is_estimate: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(16))  # predicted | manual
    plan: Mapped[ShoppingPlan] = relationship(back_populates="items")
    __table_args__ = (
        CheckConstraint("quantity > 0"),
        CheckConstraint("unit_price >= 0"),
    )


class RecommendationLog(Base):
    __tablename__ = "recommendation_logs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    variant: Mapped[str] = mapped_column(String(32))  # traditional | personalized
    strategy: Mapped[str] = mapped_column(String(32))  # popular | personalized | cold_start | opted_out
    product_ids: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class ExperimentEvent(Base):
    """Local copy of every event sent to Flagsmith, for audit and the admin dashboard."""

    __tablename__ = "experiment_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    identifier: Mapped[str] = mapped_column(String(64))
    variant: Mapped[str] = mapped_column(String(32))
    event_name: Mapped[str] = mapped_column(String(64))
    value: Mapped[float | None] = mapped_column(Float)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    sent_to_flagsmith: Mapped[bool] = mapped_column(Boolean, default=False)
    # Which experiment and configuration version the event belongs to (None = the original recommendation experiment).
    experiment: Mapped[str | None] = mapped_column(String(64))
    experiment_version: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class ScreenDetection(Base):
    """Shopping activity spotted on the customer's screen (the screen-recording activity log).
    Only extracted text is stored here. Screenshots never leave the device unless the customer opts in to
    sharing shopping moments for training (ScreenMlSample, consent level text_and_screenshot).

    status: recorded (non-money event), pending_confirmation (a purchase/payment that needs the customer's OK),
    confirmed, rejected (the customer said it didn't happen)."""

    __tablename__ = "screen_detections"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    action: Mapped[str] = mapped_column(String(24), default="viewed")
    status: Mapped[str] = mapped_column(String(24), default="confirmed", server_default="confirmed")
    detected_name: Mapped[str] = mapped_column(String(200))
    detected_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency: Mapped[str | None] = mapped_column(String(8))
    site: Mapped[str | None] = mapped_column(String(120))
    merchant: Mapped[str | None] = mapped_column(String(120))
    brand: Mapped[str | None] = mapped_column(String(80))
    quantity: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    product_url: Mapped[str | None] = mapped_column(String(500))
    order_reference: Mapped[str | None] = mapped_column(String(64))
    detection_confidence: Mapped[float | None] = mapped_column(Float)
    extraction_confidence: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(24), default="user", server_default="user")
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    matched_product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("product_categories.id"))
    match_score: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    matched_product: Mapped[Product | None] = relationship(lazy="joined")
    purchase_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_history.id", ondelete="SET NULL"))
    __table_args__ = (
        CheckConstraint("detected_price IS NULL OR detected_price >= 0"),
        CheckConstraint("action IN ('viewed','added_to_cart','removed_from_cart','wishlisted','checkout_started',"
                        "'bought','subscription','payment')", name="ck_screen_detections_action"),
        CheckConstraint("status IN ('recorded','pending_confirmation','confirmed','rejected')", name="ck_screen_detections_status"),
        CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_screen_detections_quantity"),
        CheckConstraint("source IN ('user','desktop_ocr','browser_ocr')", name="ck_screen_detections_source"),
        Index("ix_screen_detections_customer_created", "customer_id", "created_at"),
        Index("ix_screen_detections_customer_action", "customer_id", "action"),
    )


class ScreenMlSample(Base):
    """One shopping moment captured for future model training (opt-in, see app/engines/ml_samples.py).

    Written only after the recorder saved a shopping action, linked to that detection (deleted with it).
    label_status: unverified (nobody checked the prediction) | verified (the customer confirmed or corrected it)
    | rejected (the customer said it was wrong). Only verified rows are ground truth."""

    __tablename__ = "screen_ml_samples"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    detection_id: Mapped[int] = mapped_column(ForeignKey("screen_detections.id", ondelete="CASCADE"), unique=True)
    detector: Mapped[str] = mapped_column(String(64))  # model id, e.g. screen-activity/rules-ocr-v1
    predicted_action: Mapped[str] = mapped_column(String(24))
    predicted_activity: Mapped[str] = mapped_column(String(24))
    detection_confidence: Mapped[float | None] = mapped_column(Float)
    extraction_confidence: Mapped[float | None] = mapped_column(Float)
    predicted: Mapped[dict] = mapped_column(JSON, default=dict)  # name, price, currency, quantity, site as read
    ocr_lines: Mapped[list] = mapped_column(JSON, default=list)  # redacted text + layout
    screenshot_jpeg: Mapped[bytes | None] = mapped_column(LargeBinary)
    screenshot_width: Mapped[int | None] = mapped_column(Integer)
    screenshot_height: Mapped[int | None] = mapped_column(Integer)
    consent_level: Mapped[str] = mapped_column(String(24))
    label_status: Mapped[str] = mapped_column(String(16), default="unverified", server_default="unverified")
    verified_activity: Mapped[str | None] = mapped_column(String(24))
    is_correct: Mapped[bool | None] = mapped_column(Boolean)
    verification_source: Mapped[str | None] = mapped_column(String(24))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        CheckConstraint("label_status IN ('unverified','verified','rejected')", name="ck_screen_ml_samples_label"),
        CheckConstraint("consent_level IN ('text','text_and_screenshot')", name="ck_screen_ml_samples_consent"),
        CheckConstraint("screenshot_jpeg IS NULL OR consent_level = 'text_and_screenshot'", name="ck_screen_ml_samples_shot"),
        CheckConstraint("predicted_action IN ('added_to_cart','removed_from_cart','wishlisted','checkout_started',"
                        "'bought','subscription','payment')", name="ck_screen_ml_samples_action"),
        Index("ix_screen_ml_samples_label", "label_status", "predicted_activity"),
    )


class ScreenTransaction(Base):
    """Money that moved, found on screen (purchase, subscription or other payment). Only `confirmed` rows count as
    spending; pending rows wait for the customer, refunded/cancelled rows are kept but excluded."""

    __tablename__ = "screen_transactions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"))
    detection_id: Mapped[int | None] = mapped_column(ForeignKey("screen_detections.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(16))
    merchant: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(200))
    category: Mapped[str | None] = mapped_column(String(60))
    quantity: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(8), default="INR", server_default="INR")
    status: Mapped[str] = mapped_column(String(24))
    confirmation_source: Mapped[str | None] = mapped_column(String(32))
    confidence: Mapped[float | None] = mapped_column(Float)
    order_reference: Mapped[str | None] = mapped_column(String(64))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    __table_args__ = (
        CheckConstraint("kind IN ('purchase','subscription','payment')", name="ck_screen_tx_kind"),
        CheckConstraint("status IN ('pending_confirmation','confirmed','cancelled','refunded')", name="ck_screen_tx_status"),
        CheckConstraint("amount > 0", name="ck_screen_tx_amount"),
        CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_screen_tx_quantity"),
        Index("ix_screen_tx_customer_time", "customer_id", "occurred_at"),
        Index("ix_screen_tx_customer_merchant", "customer_id", "merchant"),
        Index("uq_screen_tx_order", "customer_id", "merchant", "order_reference", unique=True,
              postgresql_where="order_reference IS NOT NULL"),
    )


class RecurringExpense(Base):
    """A subscription or regular payment found in the customer's confirmed screen transactions."""

    __tablename__ = "recurring_expenses"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    group_key: Mapped[str] = mapped_column(String(200))
    merchant: Mapped[str] = mapped_column(String(120))
    expense_name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str | None] = mapped_column(String(60))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(8))
    billing_interval: Mapped[str] = mapped_column(String(16))
    interval_days: Mapped[float] = mapped_column(Float)
    estimated_next_payment: Mapped[date | None] = mapped_column(Date)
    last_payment_date: Mapped[date] = mapped_column(Date)
    occurrence_count: Mapped[int] = mapped_column(Integer)
    confidence: Mapped[float] = mapped_column(Float)
    detection_status: Mapped[str] = mapped_column(String(16))
    user_decision: Mapped[str | None] = mapped_column(String(16))
    evidence: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    __table_args__ = (
        CheckConstraint("billing_interval IN ('weekly','monthly','quarterly','half_yearly','yearly','custom')",
                        name="ck_recurring_exp_interval"),
        CheckConstraint("detection_status IN ('possible','likely')", name="ck_recurring_exp_status"),
        CheckConstraint("user_decision IS NULL OR user_decision IN ('confirmed','dismissed')", name="ck_recurring_exp_decision"),
        UniqueConstraint("customer_id", "group_key", "currency", name="uq_recurring_exp_group"),
    )