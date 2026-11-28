"""Database-backed business logic. Routes stay thin; engines stay pure."""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session

from app import db as dbmod
from app.config import Settings
from app.engines import budget as budget_engine
from app.engines import catalogue as catalogue_engine
from app.engines import budget_intelligence as bi
from app.experiment import BUDGET_EVENTS, SHOPPING, SHOPPING_BUDGET
from app.engines import chat as chat_engine
from app.engines import expenses as expenses_engine
from app.engines import recurring_expenses as recurring_expenses_engine
from app.engines import ml_samples as ml_samples_engine
from app.engines import screen_activity
from app.engines import shopping_links
from app.engines import web_picks
from app.engines import insights as insights_engine
from app.engines import recommend as rec_engine
from app.engines.interest import InterestEvent, compute_profile
from app.engines.recurring import Pattern, PurchaseLine, detect
from app.engines import screen_match
from app.experiment import (
    EVENT_ADD_TO_CART,
    EVENT_ENGAGEMENT,
    EVENT_ORDER_VALUE,
    EVENT_PURCHASE,
    EVENT_REC_CLICK,
    PERSONALIZED,
    TRADITIONAL,
    Experimentation,
)
from app.models import (
    ActivityEvent,
    BudgetPreference,
    BudgetPrediction,
    CartItem,
    Customer,
    CustomerSession,
    ExperimentEvent,
    InterestProfile,
    PredictedItem,
    Product,
    ProductCategory,
    Purchase,
    RecommendationLog,
    RecurringExpense,
    RecurringPattern,
    ScreenDetection,
    ScreenMlSample,
    ScreenTransaction,
    ShoppingPlan,
    ShoppingPlanItem,
    WishlistItem,
    new_id,
    now,
)


# ---------------------------------------------------------------- identity
def resolve_customer(db: Session, session_id: str, customer_id: str | None, simulated: bool = False) -> Customer:
    """Registered customers use their persistent ID; anonymous visitors get a customer bound to the session."""
    if customer_id:
        customer = db.get(Customer, customer_id)
        if customer is None or customer.kind != "registered":
            raise LookupError("Unknown customer")
    else:
        sess = db.get(CustomerSession, session_id)
        customer = db.get(Customer, sess.customer_id) if sess else None
        if customer is None:
            customer = Customer(kind="anonymous", is_simulated=simulated,
                                display_name="Simulated shopper" if simulated else "Guest")
            db.add(customer)
            db.flush()
    sess = db.get(CustomerSession, session_id)
    if sess is None:
        db.add(CustomerSession(id=session_id, customer_id=customer.id))
    else:
        sess.customer_id = customer.id
        sess.last_seen_at = now()
    db.commit()
    return customer


def experiment_identifier(customer: Customer) -> str:
    # Stable per customer, so a customer always stays in the same variation.
    return f"cust_{customer.id}"


# ---------------------------------------------------------------- catalogue
def product_dict(p: Product) -> dict:
    return {
        "id": p.id, "sku": p.sku, "name": p.name, "brand": p.brand, "price": str(p.price), "unit": p.unit,
        "tags": p.tags, "rating": p.rating, "rating_count": p.rating_count, "image": p.image,
        "is_consumable": p.is_consumable, "units_sold": p.units_sold,
        "category": {"id": p.category.id, "slug": p.category.slug, "name": p.category.name, "group": p.category.group},
    }


def all_products(db: Session) -> list[Product]:
    return list(db.scalars(select(Product).order_by(Product.id)))


def catalog_items(products: list[Product]) -> list[rec_engine.CatalogItem]:
    return [
        rec_engine.CatalogItem(
            id=p.id, name=p.name, category_slug=p.category.slug, category_name=p.category.name,
            group=p.category.group, tags=tuple(p.tags), rating=p.rating, rating_count=p.rating_count,
            popularity=p.units_sold, is_consumable=p.is_consumable,
        )
        for p in products
    ]


def related_map(db: Session) -> dict[str, list[str]]:
    return {c.slug: list(c.related) for c in db.scalars(select(ProductCategory))}


# ---------------------------------------------------------------- tracking
def record_event(db: Session, customer: Customer, session_id: str | None, event_type: str, *,
                 product_id: int | None = None, category_id: int | None = None, query: str | None = None,
                 dwell_seconds: float | None = None, source: str | None = None, attributes: dict | None = None,
                 at: datetime | None = None) -> ActivityEvent | None:
    """Behavioural events are only stored while personalization is enabled. Purchases are recorded as orders."""
    if not customer.personalization_enabled and event_type != "purchase":
        return None
    if product_id is not None and category_id is None:
        product = db.get(Product, product_id)
        if product is None:
            raise LookupError("Unknown product")
        category_id = product.category_id
        attributes = {"price": str(product.price), "tags": product.tags, "brand": product.brand, **(attributes or {})}
    event = ActivityEvent(
        customer_id=customer.id, session_id=session_id, event_type=event_type, product_id=product_id,
        category_id=category_id, query=query[:200] if query else None, dwell_seconds=dwell_seconds,
        source=source, attributes=attributes or {}, created_at=at or now(),
    )
    db.add(event)
    return event


def interest_events(db: Session, customer_id: str, since_days: int = 120) -> list[InterestEvent]:
    rows = db.execute(
        select(ActivityEvent.event_type, ProductCategory.slug, ProductCategory.name, ProductCategory.group,
               ActivityEvent.created_at, ActivityEvent.dwell_seconds)
        .join(ProductCategory, ProductCategory.id == ActivityEvent.category_id)
        .where(ActivityEvent.customer_id == customer_id,
               ActivityEvent.created_at >= now() - timedelta(days=since_days))
    ).all()
    return [InterestEvent(*row) for row in rows]


def refresh_profile(db: Session, customer: Customer, settings: Settings) -> dict:
    weights = {
        "purchase": settings.weight_purchase, "add_to_cart": settings.weight_add_to_cart,
        "wishlist": settings.weight_wishlist, "search": settings.weight_search, "click": settings.weight_click,
        "view": settings.weight_view, "remove_from_cart": settings.weight_remove_from_cart,
        "skip": settings.weight_skip,
    }
    profile = compute_profile(interest_events(db, customer.id), weights, now())
    row = db.get(InterestProfile, customer.id)
    if row is None:
        db.add(InterestProfile(customer_id=customer.id, profile=profile, computed_at=now()))
    else:
        row.profile, row.computed_at = profile, now()
    db.commit()
    return profile


# ---------------------------------------------------------------- recommendations
def recommendations(db: Session, customer: Customer, settings: Settings, exp: Experimentation,
                    limit: int = 8) -> dict:
    products = all_products(db)
    by_id = {p.id: p for p in products}
    catalog = catalog_items(products)
    profile = refresh_profile(db, customer, settings)

    if not customer.personalization_enabled:
        # Opted out: not enrolled in the experiment, no behavioural data used.
        assignment_variant, enrolled, source = TRADITIONAL, False, "opted_out"
        result = rec_engine.traditional(catalog, limit, strategy="opted_out")
    else:
        assignment = exp.assign(experiment_identifier(customer))
        assignment_variant, enrolled, source = assignment.variant, assignment.enrolled, assignment.source
        cart = set(db.scalars(select(CartItem.product_id).where(CartItem.customer_id == customer.id)))
        if assignment_variant == TRADITIONAL:
            result = rec_engine.traditional(catalog, limit, exclude=cart)
        else:
            recent = list(db.scalars(
                select(ActivityEvent.product_id)
                .where(ActivityEvent.customer_id == customer.id, ActivityEvent.product_id.is_not(None),
                       ActivityEvent.event_type.in_(["view", "click", "add_to_cart", "wishlist", "dwell"]))
                .order_by(ActivityEvent.created_at.desc()).limit(30)
            ))
            purchased = dict(db.execute(
                select(Purchase.product_id, func.count(func.distinct(func.date(Purchase.purchased_at))))
                .where(Purchase.customer_id == customer.id).group_by(Purchase.product_id)
            ).all())
            signals = rec_engine.CustomerSignals(
                category_scores={c["slug"]: c["score"] for c in profile["categories"]},
                total_weight=profile["total_weight"],
                recent_products=list(dict.fromkeys(recent)),
                purchased=purchased,
                cart=cart,
                wishlist=set(db.scalars(select(WishlistItem.product_id).where(WishlistItem.customer_id == customer.id))),
            )
            result = rec_engine.personalized(catalog, signals, related_map(db), limit)

    db.add(RecommendationLog(customer_id=customer.id, variant=assignment_variant, strategy=result["strategy"],
                             product_ids=[i["product_id"] for i in result["items"]]))
    db.commit()
    return {
        "variant": assignment_variant,
        "variant_label": "B · AI-personalized" if assignment_variant == PERSONALIZED else "A · Traditional",
        "enrolled": enrolled,
        "assignment_source": source,
        "strategy": result["strategy"],
        "items": [{**i, "product": product_dict(by_id[i["product_id"]])} for i in result["items"]],
        "profile": profile_summary(profile),
    }


def profile_summary(profile: dict) -> dict:
    return {k: profile[k] for k in ("primary", "secondary", "emerging", "declining", "confidence",
                                    "interaction_count", "groups", "categories", "computed_at")}


def track_experiment(db: Session, customer: Customer, exp: Experimentation, variant: str, event: str,
                     value: float | None = None, product_id: int | None = None) -> None:
    if not customer.personalization_enabled:
        return
    identifier = experiment_identifier(customer)
    sent = exp.track(event, identifier, value)
    db.add(ExperimentEvent(customer_id=customer.id, identifier=identifier, variant=variant, event_name=event,
                           value=value, product_id=product_id, sent_to_flagsmith=sent))


def handle_interaction(db: Session, customer: Customer, session_id: str, exp: Experimentation, *, event_type: str,
                       product_id: int | None, category_id: int | None, query: str | None,
                       dwell_seconds: float | None, source: str | None, variant: str | None) -> None:
    record_event(db, customer, session_id, event_type, product_id=product_id, category_id=category_id,
                 query=query, dwell_seconds=dwell_seconds, source=source)
    if source == "recommendation" and variant in (TRADITIONAL, PERSONALIZED):
        if event_type == "click":
            track_experiment(db, customer, exp, variant, EVENT_REC_CLICK, product_id=product_id)
        if event_type in ("click", "wishlist", "add_to_cart"):
            track_experiment(db, customer, exp, variant, EVENT_ENGAGEMENT, product_id=product_id)
    db.commit()


# ---------------------------------------------------------------- cart, wishlist, checkout
def cart_view(db: Session, customer: Customer) -> dict:
    items = list(db.scalars(select(CartItem).where(CartItem.customer_id == customer.id).order_by(CartItem.id)))
    total = sum((i.product.price * i.quantity for i in items), Decimal(0))
    return {"items": [{"product": product_dict(i.product), "quantity": i.quantity, "source": i.source}
                      for i in items], "total": str(budget_engine.money(total))}


def add_to_cart(db: Session, customer: Customer, session_id: str, exp: Experimentation, product_id: int,
                quantity: int, source: str | None, variant: str | None) -> dict:
    if db.get(Product, product_id) is None:
        raise LookupError("Unknown product")
    item = db.scalar(select(CartItem).where(CartItem.customer_id == customer.id, CartItem.product_id == product_id))
    if item:
        item.quantity += quantity
    else:
        db.add(CartItem(customer_id=customer.id, product_id=product_id, quantity=quantity, source=source))
    handle_interaction(db, customer, session_id, exp, event_type="add_to_cart", product_id=product_id,
                       category_id=None, query=None, dwell_seconds=None, source=source, variant=variant)
    if variant in (TRADITIONAL, PERSONALIZED) and customer.personalization_enabled:
        track_experiment(db, customer, exp, variant, EVENT_ADD_TO_CART, product_id=product_id)
        db.commit()
    return cart_view(db, customer)


def remove_from_cart(db: Session, customer: Customer, session_id: str, product_id: int) -> dict:
    item = db.scalar(select(CartItem).where(CartItem.customer_id == customer.id, CartItem.product_id == product_id))
    if item:
        db.delete(item)
        record_event(db, customer, session_id, "remove_from_cart", product_id=product_id, source="cart")
        db.commit()
    return cart_view(db, customer)


def toggle_wishlist(db: Session, customer: Customer, session_id: str, exp: Experimentation, product_id: int,
                    source: str | None, variant: str | None) -> dict:
    if db.get(Product, product_id) is None:
        raise LookupError("Unknown product")
    item = db.scalar(select(WishlistItem).where(WishlistItem.customer_id == customer.id,
                                                WishlistItem.product_id == product_id))
    if item:
        db.delete(item)
        db.commit()
    else:
        db.add(WishlistItem(customer_id=customer.id, product_id=product_id))
        handle_interaction(db, customer, session_id, exp, event_type="wishlist", product_id=product_id,
                           category_id=None, query=None, dwell_seconds=None, source=source, variant=variant)
    return {"product_ids": list(db.scalars(select(WishlistItem.product_id)
                                           .where(WishlistItem.customer_id == customer.id)))}


def checkout(db: Session, customer: Customer, session_id: str, exp: Experimentation, variant: str | None) -> dict:
    """Only an explicit checkout by the customer creates purchases. Nothing is ever bought automatically."""
    items = list(db.scalars(select(CartItem).where(CartItem.customer_id == customer.id)))
    if not items:
        raise ValueError("Cart is empty")
    order_id, at = new_id()[:12], now()
    total = Decimal(0)
    for item in items:
        db.add(Purchase(customer_id=customer.id, order_id=order_id, product_id=item.product_id,
                        quantity=item.quantity, unit_price=item.product.price, purchased_at=at,
                        source="simulated" if customer.is_simulated else "checkout"))
        item.product.units_sold += item.quantity
        record_event(db, customer, session_id, "purchase", product_id=item.product_id, source="checkout", at=at)
        total += item.product.price * item.quantity
        db.delete(item)
    if variant in (TRADITIONAL, PERSONALIZED):
        track_experiment(db, customer, exp, variant, EVENT_PURCHASE)
        track_experiment(db, customer, exp, variant, EVENT_ORDER_VALUE, value=float(total))
    db.commit()
    return {"order_id": order_id, "total": str(budget_engine.money(total)), "items": len(items)}


# ---------------------------------------------------------------- privacy
def set_personalization(db: Session, customer: Customer, enabled: bool) -> None:
    customer.personalization_enabled = enabled
    db.commit()


def clear_activity(db: Session, customer: Customer) -> dict:
    """Deletes browsing activity, screen detections, interest profile and experiment event copies.
    Purchases (orders) are kept."""
    counts = {}
    for model in (ActivityEvent, InterestProfile, ExperimentEvent, RecommendationLog, ScreenDetection):
        counts[model.__tablename__] = db.execute(delete(model).where(model.customer_id == customer.id)).rowcount
    db.commit()
    return counts


# ---------------------------------------------------------------- old experience
def shopping_choices(db: Session, customer: Customer, settings: Settings) -> dict:
    profile = refresh_profile(db, customer, settings)
    purchases = list(db.scalars(select(Purchase).where(Purchase.customer_id == customer.id)
                                .order_by(Purchase.purchased_at.desc())))
    events = list(db.scalars(select(ActivityEvent).where(ActivityEvent.customer_id == customer.id)
                             .order_by(ActivityEvent.created_at.desc()).limit(2000)))
    products = {p.id: p for p in all_products(db)}

    explored = {e.product_id for e in events if e.product_id and e.event_type in ("view", "click", "dwell", "purchase")}
    group_counts = Counter(products[e.product_id].category.group for e in events
                           if e.product_id and e.event_type != "impression")
    total_group = sum(group_counts.values()) or 1
    occasions: dict[int, set[str]] = defaultdict(set)
    for p in purchases:
        occasions[p.product_id].add(p.purchased_at.date().isoformat())
    frequent = sorted(occasions.items(), key=lambda kv: len(kv[1]), reverse=True)[:6]

    monthly: dict[str, dict] = defaultdict(lambda: {"purchases": 0, "spend": Decimal(0), "views": 0})
    for p in purchases:
        m = monthly[p.purchased_at.strftime("%Y-%m")]
        m["purchases"] += 1
        m["spend"] += p.unit_price * p.quantity
    for e in events:
        if e.event_type in ("view", "click"):
            monthly[e.created_at.strftime("%Y-%m")]["views"] += 1

    # interest change over time: weekly share of interactions per group (last 8 weeks)
    weekly: dict[str, Counter] = defaultdict(Counter)
    for e in events:
        if e.product_id and e.event_type not in ("impression",):
            week = (e.created_at - timedelta(days=e.created_at.weekday())).date().isoformat()
            weekly[week][products[e.product_id].category.group] += 1
    weeks = sorted(weekly)[-8:]

    recent_views = []
    for e in events:
        if e.event_type == "view" and e.product_id and e.product_id not in {r["id"] for r in recent_views}:
            recent_views.append(product_dict(products[e.product_id]))
        if len(recent_views) == 10:
            break
    return {
        "customer": customer_dict(customer),
        "identity": {
            "products_explored": len(explored),
            "total_purchases": len({p.order_id for p in purchases}),
            "items_purchased": sum(p.quantity for p in purchases),
            "total_spend": str(budget_engine.money(sum((p.unit_price * p.quantity for p in purchases), Decimal(0)))),
            "favourite_categories": [g for g, _ in group_counts.most_common(3)],
            "most_purchased": [{"product": product_dict(products[pid]), "times": len(days)} for pid, days in frequent],
        },
        "interests": profile_summary(profile),
        "category_distribution": [{"group": g, "count": c, "share": round(c / total_group, 4)}
                                  for g, c in group_counts.most_common()],
        "monthly_activity": [{"month": k, "purchases": v["purchases"], "spend": float(v["spend"]), "views": v["views"]}
                             for k, v in sorted(monthly.items())][-12:],
        "interest_over_time": [{"week": w, **dict(weekly[w])} for w in weeks],
        "purchase_timeline": [
            {"date": p.purchased_at.isoformat(), "order_id": p.order_id, "product": product_dict(p.product),
             "quantity": p.quantity, "unit_price": str(p.unit_price), "repeat_count": len(occasions[p.product_id])}
            for p in purchases[:120]
        ],
        "recently_viewed": recent_views,
        "searches": [{"query": e.query, "at": e.created_at.isoformat()} for e in events
                     if e.event_type == "search" and e.query][:15],
        "screen_detections": recent_screen_detections(db, customer, 10),
        "wishlist": [product_dict(w.product) for w in db.scalars(select(WishlistItem)
                                                                 .where(WishlistItem.customer_id == customer.id))],
        "cart_activity": [
            {"type": e.event_type, "product": product_dict(products[e.product_id]), "at": e.created_at.isoformat()}
            for e in events if e.event_type in ("add_to_cart", "remove_from_cart") and e.product_id
        ][:15],
    }


def customer_dict(c: Customer) -> dict:
    return {"id": c.id, "kind": c.kind, "display_name": c.display_name, "is_demo": c.is_demo,
            "personalization_enabled": c.personalization_enabled}


# ---------------------------------------------------------------- recurring + budget prediction
PREDICTION_STEPS = [
    ("history", "Analysing shopping history…"),
    ("recurring", "Detecting recurring purchases…"),
    ("restock", "Predicting restocking dates…"),
    ("expenses", "Calculating estimated expenses…"),
    ("insights", "Generating AI explanations…"),
    ("plan", "Preparing your shopping plan…"),
]


def product_info(p: Product) -> budget_engine.ProductInfo:
    return budget_engine.ProductInfo(id=p.id, name=p.name, group=p.category.group, category_slug=p.category.slug,
                                     unit=p.unit, price=p.price, rating=p.rating, tags=tuple(p.tags))


def detect_patterns(db: Session, customer_id: str, at: datetime) -> list[tuple[Product, Pattern]]:
    lines: dict[int, list[PurchaseLine]] = defaultdict(list)
    products: dict[int, Product] = {}
    for p in db.scalars(select(Purchase).where(Purchase.customer_id == customer_id)):
        lines[p.product_id].append(PurchaseLine(p.purchased_at, p.quantity, p.unit_price))
        products[p.product_id] = p.product
    result = [(products[pid], detect(ls, at)) for pid, ls in lines.items()]
    db.execute(delete(RecurringPattern).where(RecurringPattern.customer_id == customer_id))
    for product, pat in result:
        db.add(RecurringPattern(
            customer_id=customer_id, product_id=product.id, classification=pat.classification,
            purchase_count=pat.purchase_count, median_interval_days=pat.median_interval_days,
            interval_cv=pat.interval_cv, median_quantity=pat.median_quantity,
            last_purchased_at=pat.last_purchased_at, next_expected_at=pat.next_expected_at,
            confidence=pat.confidence, computed_at=at,
            evidence={"purchase_dates": pat.purchase_dates, "intervals_days": pat.intervals_days,
                      "lapsed": pat.lapsed, "last_unit_price": str(pat.last_unit_price)},
        ))
    db.commit()
    return result


def start_prediction(db: Session, customer: Customer) -> BudgetPrediction:
    today = now().date()
    prediction = BudgetPrediction(customer_id=customer.id, month=budget_engine.next_month(today),
                                  steps=[{"key": k, "label": l, "status": "pending"} for k, l in PREDICTION_STEPS])
    db.add(prediction)
    db.commit()
    return prediction


def _step(db: Session, prediction: BudgetPrediction, key: str, status: str, detail: str | None = None) -> None:
    steps = [dict(s) for s in prediction.steps]
    for s in steps:
        if s["key"] == key:
            s["status"] = status
            s["started_at" if status == "running" else "finished_at"] = now().isoformat()
            if detail:
                s["detail"] = detail
    prediction.steps = steps
    prediction.current_step = key
    db.commit()


def _month_spend(purchases: list[Purchase], first: date) -> dict[str, Decimal]:
    end = budget_engine.month_end(first)
    out: dict[str, Decimal] = defaultdict(Decimal)
    for p in purchases:
        if first <= p.purchased_at.date() <= end:
            if p.product.is_consumable:  # one-off durable purchases would swamp the trend
                out[p.product.category.group] += p.unit_price * p.quantity
    return out


def build_facts(items: list[budget_engine.ForecastItem], purchases: list[Purchase], month: date,
                total: Decimal, today: date) -> list[dict]:
    facts: list[dict] = []

    def add(kind: str, text: str, **numbers) -> None:
        facts.append({"id": len(facts) + 1, "kind": kind, "text": text, "numbers": numbers})

    month_name = month.strftime("%B")
    included = [i for i in items if i.included]
    add("summary", f"Your predicted shopping budget for {month_name} is ₹{total:,.2f} across "
                   f"{len(included)} recurring products.", total=str(total), count=len(included))
    for item in sorted(included, key=lambda i: i.pattern.confidence, reverse=True)[:4]:
        interval = round(item.pattern.median_interval_days or 0)
        add("pattern", f"You usually buy {item.product.name} every {interval} days "
                       f"(based on {item.pattern.purchase_count} purchases).",
            interval=interval, count=item.pattern.purchase_count)
    for item in [i for i in items if i.included or i.pattern.classification == "likely"][:4]:
        if item.pattern.next_expected_at and (item.pattern.median_interval_days or 0) >= 25:
            when = item.pattern.next_expected_at.date()
            if when < today:
                add("restock", f"{item.product.name} looks due for restocking now (last bought "
                               f"{item.pattern.last_purchased_at.date():%d %b}).",
                    last=f"{item.pattern.last_purchased_at.date():%d}")
            else:
                add("restock", f"Your {item.product.name} may need restocking around {when:%d %b}.", day=f"{when:%d}")
    # spending trend: last two complete months, actual purchases only
    this_month = today.replace(day=1)
    prev = (this_month - timedelta(days=1)).replace(day=1)
    prev2 = (prev - timedelta(days=1)).replace(day=1)
    a, b = _month_spend(purchases, prev2), _month_spend(purchases, prev)
    for group in sorted(set(a) | set(b)):
        if a.get(group) and b.get(group) and a[group] > 0:
            change = round(float((b[group] - a[group]) / a[group] * 100))
            if abs(change) >= 5:
                direction = "increased" if change > 0 else "decreased"
                add("trend", f"Your {group.lower()} spending {direction} by {abs(change)}% from "
                             f"{prev2:%B} (₹{a[group]:,.2f}) to {prev:%B} (₹{b[group]:,.2f}).",
                    change=abs(change), before=str(a[group]), after=str(b[group]))
    savers = sorted((i for i in items if i.savings and i.included),
                    key=lambda i: Decimal(i.savings["monthly_saving"]), reverse=True)
    if len(savers) > 2:
        total_saving = sum((Decimal(i.savings["monthly_saving"]) for i in savers), Decimal(0))
        add("savings", f"Comparing alternatives for {len(savers)} of your regular products could save "
                       f"₹{total_saving:,.2f} next month.", count=len(savers), saving=str(total_saving))
    for item in savers[:2]:
        add("savings", f"Switching {item.product.name} to {item.savings['name']} could save "
                       f"₹{Decimal(item.savings['monthly_saving']):,.2f} next month.",
            saving=item.savings["monthly_saving"])
    uncertain = [i for i in items if not i.included]
    if uncertain:
        add("uncertain", f"{len(uncertain)} products have irregular or limited purchase history, so they are "
                         f"listed as optional and not counted in the total.", count=len(uncertain))
    return facts


def run_prediction(prediction_id: str, settings: Settings) -> None:
    """Runs in a background thread. Each step updates the stored prediction so the UI shows real progress."""
    db = dbmod.session()
    prediction = db.get(BudgetPrediction, prediction_id)
    try:
        at = now()
        today = at.date()
        _step(db, prediction, "history", "running")
        purchases = list(db.scalars(select(Purchase).where(Purchase.customer_id == prediction.customer_id)))
        _step(db, prediction, "history", "done",
              f"{len(purchases)} purchase lines across {len({p.order_id for p in purchases})} orders")

        _step(db, prediction, "recurring", "running")
        patterns = detect_patterns(db, prediction.customer_id, at)
        counts = Counter(p.classification for _, p in patterns)
        _step(db, prediction, "recurring", "done",
              f"{counts['confirmed']} confirmed, {counts['likely']} likely, {counts['uncertain']} uncertain, "
              f"{counts['one_time']} one-time")

        _step(db, prediction, "restock", "running")
        catalog = [product_info(p) for p in all_products(db)]
        month, items = budget_engine.forecast([(product_info(prod), pat) for prod, pat in patterns], catalog, today)
        _step(db, prediction, "restock", "done",
              f"{sum(len(i.expected_dates) for i in items)} restocks expected in {month:%B}")

        _step(db, prediction, "expenses", "running")
        total = budget_engine.money(sum((i.estimated_cost for i in items if i.included), Decimal(0)))
        prev = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
        actual_prev = sum(_month_spend(purchases, prev).values(), Decimal(0))
        prediction.total_predicted = total
        prediction.actual_last_month = budget_engine.money(actual_prev)
        prediction.category_totals = budget_engine.category_totals(items)
        for i in items:
            db.add(PredictedItem(
                prediction_id=prediction.id, product_id=i.product.id, classification=i.pattern.classification,
                expected_quantity=i.expected_quantity, unit_price=i.unit_price, price_source=i.price_source,
                estimated_cost=i.estimated_cost, expected_dates=[d.isoformat() for d in i.expected_dates],
                confidence=i.pattern.confidence, included=i.included, evidence=i.evidence, savings=i.savings,
            ))
        _step(db, prediction, "expenses", "done", f"₹{total:,.2f} predicted")

        _step(db, prediction, "insights", "running")
        facts = build_facts(items, purchases, month, total, today)
        insights, source = insights_engine.generate(facts, settings.gemini_api_key, settings.gemini_model)
        prediction.facts = {"facts": facts}
        prediction.insights, prediction.insight_source = insights, source
        _step(db, prediction, "insights", "done",
              f"{len(insights)} insights ({'Gemini' if source != 'template' else 'templates: no Gemini key'})")

        _step(db, prediction, "plan", "running")
        prediction.status, prediction.completed_at = "completed", now()
        _step(db, prediction, "plan", "done", "Prediction saved")
    except Exception as exc:  # surfaced to the UI as a failed step
        db.rollback()
        prediction = db.get(BudgetPrediction, prediction_id)
        prediction.status, prediction.error = "failed", repr(exc)[:500]
        db.commit()
        raise
    finally:
        db.close()


def prediction_dict(db: Session, prediction: BudgetPrediction) -> dict:
    pref = db.get(BudgetPreference, prediction.customer_id)
    total = prediction.total_predicted if prediction.total_predicted is not None else Decimal(0)
    return {
        "id": prediction.id, "status": prediction.status, "current_step": prediction.current_step,
        "steps": prediction.steps, "month": prediction.month.isoformat(), "error": prediction.error,
        "total_predicted": str(total) if prediction.total_predicted is not None else None,
        "actual_last_month": str(prediction.actual_last_month) if prediction.actual_last_month is not None else None,
        "category_totals": prediction.category_totals, "insights": prediction.insights,
        "insight_source": prediction.insight_source,
        "created_at": prediction.created_at.isoformat(),
        "budget_status": budget_engine.budget_status(total, pref.monthly_budget if pref else None),
        "items": [
            {"id": i.id, "product": product_dict(i.product), "classification": i.classification,
             "expected_quantity": i.expected_quantity, "unit_price": str(i.unit_price),
             "price_source": i.price_source, "estimated_cost": str(i.estimated_cost),
             "expected_dates": i.expected_dates, "confidence": i.confidence, "included": i.included,
             "evidence": i.evidence, "savings": i.savings}
            for i in prediction.items
        ] if prediction.status == "completed" else [],
    }


def recurring_view(db: Session, customer: Customer) -> list[dict]:
    rows = list(db.scalars(select(RecurringPattern).where(RecurringPattern.customer_id == customer.id)))
    if not rows:
        detect_patterns(db, customer.id, now())
        rows = list(db.scalars(select(RecurringPattern).where(RecurringPattern.customer_id == customer.id)))
    order = {"confirmed": 0, "likely": 1, "uncertain": 2, "one_time": 3}
    rows.sort(key=lambda r: (order[r.classification], -r.confidence))
    return [
        {"product": product_dict(r.product), "classification": r.classification, "purchase_count": r.purchase_count,
         "median_interval_days": r.median_interval_days, "interval_cv": r.interval_cv,
         "median_quantity": r.median_quantity, "last_purchased_at": r.last_purchased_at.isoformat(),
         "next_expected_at": r.next_expected_at.isoformat() if r.next_expected_at else None,
         "confidence": r.confidence, "evidence": r.evidence}
        for r in rows
    ]


# ---------------------------------------------------------------- budget planner
def get_preferences(db: Session, customer: Customer) -> dict:
    pref = db.get(BudgetPreference, customer.id)
    return {"monthly_budget": str(pref.monthly_budget) if pref and pref.monthly_budget is not None else None,
            "category_limits": pref.category_limits if pref else {}}


def save_preferences(db: Session, customer: Customer, monthly_budget: Decimal | None, limits: dict) -> dict:
    pref = db.get(BudgetPreference, customer.id) or BudgetPreference(customer_id=customer.id)
    pref.monthly_budget, pref.category_limits = monthly_budget, {k: str(v) for k, v in limits.items()}
    db.add(pref)
    db.commit()
    return get_preferences(db, customer)


def plan_dict(plan: ShoppingPlan, category_limits: dict) -> dict:
    by_group: dict[str, Decimal] = defaultdict(Decimal)
    for i in plan.items:
        by_group[i.category_group] += i.unit_price * Decimal(str(i.quantity))
    total = budget_engine.money(sum(by_group.values(), Decimal(0)))
    return {
        "id": plan.id, "month": plan.month.isoformat(), "prediction_id": plan.prediction_id,
        "budget": str(plan.budget) if plan.budget is not None else None, "total": str(total),
        "status": budget_engine.budget_status(total, plan.budget), "saved_at": plan.saved_at.isoformat(),
        "category_totals": {
            g: {"total": str(budget_engine.money(v)), "limit": category_limits.get(g),
                "status": budget_engine.budget_status(v, Decimal(category_limits[g]) if category_limits.get(g) else None)}
            for g, v in by_group.items()
        },
        "items": [{"id": i.id, "product_id": i.product_id, "name": i.name, "category_group": i.category_group,
                   "quantity": i.quantity, "unit_price": str(i.unit_price), "price_is_estimate": i.price_is_estimate,
                   "source": i.source} for i in plan.items],
    }


def get_plan(db: Session, customer: Customer, month: date) -> dict | None:
    plan = db.scalar(select(ShoppingPlan).where(ShoppingPlan.customer_id == customer.id, ShoppingPlan.month == month))
    return plan_dict(plan, get_preferences(db, customer)["category_limits"]) if plan else None


def save_plan(db: Session, customer: Customer, month: date, prediction_id: str | None, budget: Decimal | None,
              items: list[dict]) -> dict:
    plan = db.scalar(select(ShoppingPlan).where(ShoppingPlan.customer_id == customer.id, ShoppingPlan.month == month))
    if plan is None:
        plan = ShoppingPlan(customer_id=customer.id, month=month)
        db.add(plan)
    if prediction_id:
        pred = db.get(BudgetPrediction, prediction_id)
        if pred is None or pred.customer_id != customer.id:
            raise LookupError("Unknown prediction")
    plan.prediction_id, plan.budget, plan.saved_at = prediction_id, budget, now()
    plan.items.clear()
    db.flush()
    total = Decimal(0)
    for it in items:
        product = db.get(Product, it["product_id"]) if it.get("product_id") else None
        if it.get("product_id") and product is None:
            raise LookupError("Unknown product")
        group = product.category.group if product else (it.get("category_group") or "Other")
        plan.items.append(ShoppingPlanItem(
            product_id=product.id if product else None, name=product.name if product else it["name"],
            category_group=group, quantity=it["quantity"], unit_price=it["unit_price"],
            price_is_estimate=(product is None) if it.get("price_is_estimate") is None else it["price_is_estimate"],
            source=it.get("source") or "manual",
        ))
        total += Decimal(str(it["unit_price"])) * Decimal(str(it["quantity"]))
    plan.total = budget_engine.money(total)
    pref = db.get(BudgetPreference, customer.id) or BudgetPreference(customer_id=customer.id, category_limits={})
    pref.monthly_budget = budget
    db.add(pref)
    db.commit()
    db.refresh(plan)
    return plan_dict(plan, pref.category_limits or {})


# ---------------------------------------------------------------- admin analytics
def admin_overview(db: Session, include_simulated: bool) -> dict:
    cust_filter = [] if include_simulated else [Customer.is_simulated.is_(False)]
    since = now() - timedelta(days=30)
    active = db.scalar(select(func.count(func.distinct(ActivityEvent.customer_id)))
                       .join(Customer, Customer.id == ActivityEvent.customer_id)
                       .where(ActivityEvent.created_at >= since, *cust_filter))
    by_group = db.execute(
        select(ProductCategory.group, func.count())
        .join(ActivityEvent, ActivityEvent.category_id == ProductCategory.id)
        .join(Customer, Customer.id == ActivityEvent.customer_id)
        .where(ActivityEvent.event_type.in_(["view", "click", "search", "dwell", "category_view"]), *cust_filter)
        .group_by(ProductCategory.group).order_by(func.count().desc())
    ).all()
    popular = db.execute(
        select(Product.name, func.sum(Purchase.quantity))
        .join(Purchase, Purchase.product_id == Product.id).join(Customer, Customer.id == Purchase.customer_id)
        .where(*cust_filter).group_by(Product.name).order_by(func.sum(Purchase.quantity).desc()).limit(8)
    ).all()
    week = func.date_trunc("week", Purchase.purchased_at)
    trend = db.execute(
        select(week, func.count(func.distinct(Purchase.order_id)), func.sum(Purchase.unit_price * Purchase.quantity))
        .join(Customer, Customer.id == Purchase.customer_id).where(*cust_filter)
        .group_by(week).order_by(week)
    ).all()
    emerging = Counter()
    for (profile,) in db.execute(select(InterestProfile.profile).join(Customer).where(*cust_filter)):
        emerging.update(profile.get("emerging", []))

    recs = db.execute(select(RecommendationLog.variant, func.count()).join(Customer)
                      .where(*cust_filter).group_by(RecommendationLog.variant)).all()
    rec_events = db.execute(
        select(ExperimentEvent.variant, ExperimentEvent.event_name, func.count(func.distinct(ExperimentEvent.customer_id)),
               func.count(), func.coalesce(func.sum(ExperimentEvent.value), 0))
        .join(Customer).where(*cust_filter).group_by(ExperimentEvent.variant, ExperimentEvent.event_name)
    ).all()
    rec_users = dict(db.execute(select(RecommendationLog.variant, func.count(func.distinct(RecommendationLog.customer_id)))
                                .join(Customer).where(*cust_filter).group_by(RecommendationLog.variant)).all())
    rec_success = db.execute(
        select(ProductCategory.group, func.count())
        .join(ActivityEvent, ActivityEvent.category_id == ProductCategory.id).join(Customer)
        .where(ActivityEvent.source == "recommendation", ActivityEvent.event_type.in_(["click", "add_to_cart"]),
               *cust_filter)
        .group_by(ProductCategory.group).order_by(func.count().desc())
    ).all()

    preds = list(db.scalars(select(BudgetPrediction).join(Customer)
                            .where(BudgetPrediction.status == "completed", *cust_filter)))
    predicted_groups = Counter()
    for p in preds:
        predicted_groups.update(p.category_totals.keys())
    accuracy = prediction_accuracy(db, preds)

    local_engagement = defaultdict(dict)
    for variant, event, users, count, value in rec_events:
        local_engagement[variant][event] = {"customers": users, "events": count, "value": float(value)}
    return {
        "include_simulated": include_simulated,
        "customers": {"active_30d": active or 0,
                      "simulated": db.scalar(select(func.count()).where(Customer.is_simulated.is_(True))) or 0},
        "most_explored": [{"group": g, "events": c} for g, c in by_group],
        "popular_products": [{"name": n, "units": int(u)} for n, u in popular],
        "purchase_trend": [{"week": w.date().isoformat(), "orders": o, "revenue": float(r or 0)} for w, o, r in trend],
        "emerging_interests": [{"group": g, "customers": c} for g, c in emerging.most_common()],
        "recommendations": {
            "generated": {v: c for v, c in recs},
            "customers_served": rec_users,
            "local_engagement": local_engagement,
            "successful_categories": [{"group": g, "engagements": c} for g, c in rec_success],
        },
        "budget": {
            "forecasts": len(preds),
            "average_predicted": float(statistics.fmean([float(p.total_predicted) for p in preds])) if preds else None,
            "recurring_categories": [{"group": g, "forecasts": c} for g, c in predicted_groups.most_common()],
            "accuracy": accuracy,
        },
    }


def prediction_accuracy(db: Session, preds: list[BudgetPrediction]) -> dict:
    """Compares a forecast with actual purchases, only once its month has fully passed."""
    today = now().date()
    evaluated = []
    for p in preds:
        end = budget_engine.month_end(p.month)
        if end >= today:
            continue
        actual = db.scalar(select(func.sum(Purchase.unit_price * Purchase.quantity)).where(
            Purchase.customer_id == p.customer_id, func.date(Purchase.purchased_at) >= p.month,
            func.date(Purchase.purchased_at) <= end, Purchase.product_id.in_([i.product_id for i in p.items if i.included])
        )) or Decimal(0)
        if p.total_predicted:
            evaluated.append(1 - min(1.0, abs(float(actual) - float(p.total_predicted)) / float(p.total_predicted)))
    if not evaluated:
        return {"evaluated": 0, "mean_accuracy": None,
                "note": "No forecast month has finished yet, so accuracy cannot be measured."}
    return {"evaluated": len(evaluated), "mean_accuracy": round(statistics.fmean(evaluated), 3), "note": None}


# ---------------------------------------------------------------- on-screen shopping assistant
def screen_detection_dict(d: ScreenDetection) -> dict:
    return {
        "id": d.id, "action": d.action, "status": d.status, "detected_name": d.detected_name,
        "detected_price": str(d.detected_price) if d.detected_price is not None else None,
        "currency": d.currency, "site": d.site, "merchant": d.merchant, "brand": d.brand, "quantity": d.quantity,
        "product_url": d.product_url, "order_reference": d.order_reference,
        "detection_confidence": d.detection_confidence, "extraction_confidence": d.extraction_confidence,
        "source": d.source, "keywords": d.keywords, "match_score": d.match_score,
        "matched_product": product_dict(d.matched_product) if d.matched_product else None,
        "created_at": d.created_at.isoformat(), "resolved_at": d.resolved_at.isoformat() if d.resolved_at else None,
    }


SCREEN_EVENT = {"viewed": "view", "added_to_cart": "add_to_cart", "removed_from_cart": "remove_from_cart",
                "wishlisted": "wishlist", "checkout_started": "add_to_cart", "bought": "purchase"}
# A purchase row needs a near-certain match: a similar product from another brand must not become a purchase
# of ours. Weaker matches still count as interest.
PURCHASE_MATCH_THRESHOLD = 0.75
SCREEN_DUPLICATE_WINDOW = timedelta(hours=6)
LEDGER_KIND = {"bought": "purchase", "subscription": "subscription", "payment": "payment"}


def _catalogue_purchase(db: Session, customer: Customer, d: ScreenDetection, product: Product) -> None:
    """A CONFIRMED purchase of a catalogue product on another site also feeds recurring-purchase detection."""
    if d.purchase_id is not None:
        return
    inr = d.currency in (None, "INR", "₹")
    purchase = Purchase(customer_id=customer.id, order_id=f"scr-{new_id()[:8]}", product_id=product.id, quantity=d.quantity,
                        unit_price=d.detected_price if (d.detected_price is not None and inr) else product.price,
                        source="screen")
    db.add(purchase)
    db.flush()
    d.purchase_id = purchase.id


def _ledger_for(db: Session, d: ScreenDetection) -> ScreenTransaction | None:
    return db.scalar(select(ScreenTransaction).where(ScreenTransaction.detection_id == d.id))


def _write_ledger(db: Session, customer: Customer, d: ScreenDetection, status: str, source: str | None) -> None:
    if d.action not in LEDGER_KIND or d.detected_price is None:
        return
    tx = _ledger_for(db, d)
    amount = (d.detected_price * d.quantity) if d.action == "bought" else d.detected_price
    if tx is None:
        tx = ScreenTransaction(customer_id=customer.id, detection_id=d.id, kind=LEDGER_KIND[d.action],
                               merchant=d.merchant or d.site or "Unknown merchant", description=d.detected_name[:200],
                               category=d.category_id and db.get(ProductCategory, d.category_id).group,
                               quantity=d.quantity, amount=amount, currency=(d.currency or "INR")[:8], status=status,
                               confirmation_source=source, confidence=d.detection_confidence,
                               order_reference=d.order_reference, occurred_at=d.created_at)
        db.add(tx)
    else:
        tx.status, tx.confirmation_source = status, source or tx.confirmation_source
        tx.amount, tx.quantity, tx.description = amount, d.quantity, d.detected_name[:200]
        tx.merchant = d.merchant or d.site or tx.merchant


def record_screen_detection(db: Session, customer: Customer, session_id: str, *, name: str, price: Decimal | None,
                            currency: str | None, site: str | None, keywords: list[str], action: str = "viewed",
                            confirmation: str = "user", merchant: str | None = None, brand: str | None = None,
                            quantity: int = 1, product_url: str | None = None, order_reference: str | None = None,
                            detection_confidence: float | None = None, extraction_confidence: float | None = None,
                            source: str | None = None, product_role: str | None = None,
                            product_role_confidence: float | None = None, product_role_source: str | None = None) -> dict:
    """Stores shopping activity spotted on screen and feeds it to the interest engine.

    confirmation='user': the customer confirmed it (browser popup, desktop Save). confirmation='auto': the desktop
    assistant saved it on its own; then a purchase/payment is CONFIRMED only with an order/transaction reference read
    with high confidence, otherwise it waits as pending_confirmation and is not counted as spending. Views, carts,
    wishlists and checkouts never create a purchase."""
    if not customer.personalization_enabled:
        raise PermissionError("Personalisation is off")
    merchant = merchant or screen_activity.merchant_from_site(site)
    window = screen_activity.DUPLICATE_WINDOW.get(action, SCREEN_DUPLICATE_WINDOW)
    # The same screen is captured again and again: same product, action and site within the window is one event.
    dup_filter = [ScreenDetection.customer_id == customer.id, ScreenDetection.action == action,
                  func.lower(ScreenDetection.detected_name) == name.lower(), ScreenDetection.site.is_not_distinct_from(site),
                  ScreenDetection.created_at >= now() - window]
    if order_reference:
        dup_filter = [ScreenDetection.customer_id == customer.id, ScreenDetection.order_reference == order_reference,
                      ScreenDetection.merchant.is_not_distinct_from(merchant)]
    duplicate = db.scalars(select(ScreenDetection).where(*dup_filter).order_by(ScreenDetection.created_at.desc()).limit(1)).first()
    if duplicate is not None:
        return {**screen_detection_dict(duplicate), "category": None, "similar": [], "price_comparison": None,
                "recorded_as_purchase": duplicate.purchase_id is not None, "duplicate": True}

    decision = screen_activity.decide(action, confirmation=confirmation, detection_confidence=detection_confidence,
                                      order_reference=order_reference, has_amount=price is not None,
                                      product_role=product_role, product_role_confidence=product_role_confidence,
                                      product_role_source=product_role_source)
    products = all_products(db)
    catalog = [screen_match.CatalogEntry(p.id, p.name, p.brand, p.category_id, p.category.name, p.category.group,
                                         tuple(p.tags)) for p in products]
    result = screen_match.match(name, catalog)
    detection = ScreenDetection(customer_id=customer.id, action=action, status=decision.status, detected_name=name,
                                detected_price=price, currency=currency, site=site, merchant=merchant, brand=brand,
                                quantity=quantity, product_url=product_url, order_reference=order_reference,
                                detection_confidence=detection_confidence, extraction_confidence=extraction_confidence,
                                source=source or ("user" if confirmation == "user" else "desktop_ocr"),
                                keywords=keywords, matched_product_id=result.product_id, category_id=result.category_id,
                                match_score=result.score, resolved_at=now() if decision.status == "confirmed" else None)
    db.add(detection)
    db.flush()
    recorded_purchase = False
    if result.product_id and action in SCREEN_EVENT:
        product = next(p for p in products if p.id == result.product_id)
        event = SCREEN_EVENT[action]
        if action == "bought" and (decision.status != "confirmed" or result.score < PURCHASE_MATCH_THRESHOLD):
            event = "add_to_cart"  # strong intent, but not a confirmed purchase of this exact product
        elif action == "bought":
            _catalogue_purchase(db, customer, detection, product)
            recorded_purchase = True
        record_event(db, customer, session_id, event, product_id=product.id, source="screen",
                     attributes={"detected_name": name, "site": site})
    elif result.category_id and action not in ("subscription", "payment"):
        record_event(db, customer, session_id, "category_view", category_id=result.category_id, source="screen",
                     attributes={"detected_name": name, "site": site, "action": action})
    if decision.ledger_status:
        _write_ledger(db, customer, detection, decision.ledger_status, decision.confirmation_source)
    db.commit()
    db.refresh(detection)

    by_id = {p.id: p for p in products}
    category_id = result.category_id
    similar = sorted((p for p in products if p.category_id == category_id and p.id != result.product_id),
                     key=lambda p: (-p.rating, p.price))[:4] if category_id else []
    comparison = None
    if result.product_id and price is not None and (currency in (None, "INR", "₹")):
        ours = by_id[result.product_id].price
        comparison = {"shopwise_price": str(ours), "detected_price": str(budget_engine.money(price)),
                      "difference": str(budget_engine.money(price - ours))}
    category = db.get(ProductCategory, category_id) if category_id else None
    return {
        **screen_detection_dict(detection),
        "category": {"id": category.id, "name": category.name, "group": category.group} if category else None,
        "similar": [product_dict(p) for p in similar],
        "price_comparison": comparison,
        "recorded_as_purchase": recorded_purchase,
        "requires_confirmation": decision.status == "pending_confirmation",
        "duplicate": False,
    }


def resolve_screen_detection(db: Session, customer: Customer, detection_id: int, decision: str, *,
                             price: Decimal | None = None, quantity: int | None = None) -> dict | None:
    """The customer's answer to a confirmation card. decision: confirm_purchase | added_to_cart | not_purchased | ignore."""
    d = db.get(ScreenDetection, detection_id)
    if d is None or d.customer_id != customer.id:
        return None
    if price is not None:
        d.detected_price = price
    if quantity is not None:
        d.quantity = quantity
    tx = _ledger_for(db, d)
    if decision == "confirm_purchase":
        if d.action not in LEDGER_KIND:
            d.action = "bought"
        if d.detected_price is None:
            raise ValueError("Enter the amount you paid to confirm this purchase")
        d.status = "confirmed"
        _write_ledger(db, customer, d, "confirmed", "user_confirmed")
        if d.action == "bought" and d.matched_product_id and d.match_score >= PURCHASE_MATCH_THRESHOLD:
            _catalogue_purchase(db, customer, d, db.get(Product, d.matched_product_id))
    elif decision == "added_to_cart":
        d.action, d.status = "added_to_cart", "confirmed"
        if tx is not None:
            db.delete(tx)  # it was never a payment
    elif decision in ("not_purchased", "ignore"):
        d.status = "rejected"
        if tx is not None:
            db.delete(tx)
    else:
        raise ValueError("Unknown decision")
    d.resolved_at = now()
    _label_ml_sample(db, d, decision)
    db.commit()
    db.refresh(d)
    return screen_detection_dict(d)


def update_screen_detection(db: Session, customer: Customer, detection_id: int, changes: dict) -> dict | None:
    """Corrects what was read (name, price, quantity, merchant). The confirmation state is changed only by resolve."""
    d = db.get(ScreenDetection, detection_id)
    if d is None or d.customer_id != customer.id:
        return None
    for field, column in (("name", "detected_name"), ("price", "detected_price"), ("quantity", "quantity"),
                          ("merchant", "merchant"), ("currency", "currency")):
        if changes.get(field) is not None:
            setattr(d, column, changes[field])
    tx = _ledger_for(db, d)
    if tx is not None:
        _write_ledger(db, customer, d, tx.status, tx.confirmation_source)
    db.commit()
    db.refresh(d)
    return screen_detection_dict(d)


def delete_screen_detection(db: Session, customer: Customer, detection_id: int) -> bool:
    """Undo / delete: removes the detection, its ledger row, the purchase line it created and the interest event it
    recorded (same customer, source 'screen', same detected name, written in the same request)."""
    d = db.get(ScreenDetection, detection_id)
    if d is None or d.customer_id != customer.id:
        return False
    events = db.scalars(select(ActivityEvent).where(
        ActivityEvent.customer_id == customer.id, ActivityEvent.source == "screen",
        ActivityEvent.created_at.between(d.created_at - timedelta(seconds=5), d.created_at + timedelta(seconds=5)),
    ))
    for e in events:
        if (e.attributes or {}).get("detected_name") == d.detected_name:
            db.delete(e)
    if (tx := _ledger_for(db, d)) is not None:
        db.delete(tx)
    purchase_id = d.purchase_id
    db.delete(d)
    db.flush()
    if purchase_id is not None and (purchase := db.get(Purchase, purchase_id)) is not None:
        db.delete(purchase)
    db.commit()
    return True


def recent_screen_detections(db: Session, customer: Customer, limit: int = 20, action: str | None = None,
                             before_id: int | None = None, status: str | None = None) -> list[dict]:
    stmt = select(ScreenDetection).where(ScreenDetection.customer_id == customer.id)
    if action:
        stmt = stmt.where(ScreenDetection.action == action)
    if status:
        stmt = stmt.where(ScreenDetection.status == status)
    if before_id:
        stmt = stmt.where(ScreenDetection.id < before_id)
    rows = db.scalars(stmt.order_by(ScreenDetection.id.desc()).limit(limit))
    return [screen_detection_dict(d) for d in rows]


# ---------------------------------------------------------------- screen cart, ledger, recurring, expenses
def _screen_events(db: Session, customer: Customer, actions: tuple[str, ...]) -> list[screen_activity.Event]:
    rows = db.scalars(select(ScreenDetection).where(ScreenDetection.customer_id == customer.id,
                                                    ScreenDetection.action.in_(actions)))
    return [screen_activity.Event(d.id, d.action, d.status, d.detected_name, d.merchant or d.site,
                                  str(d.detected_price) if d.detected_price is not None else None, d.currency,
                                  d.quantity, d.created_at) for d in rows]


def screen_cart(db: Session, customer: Customer) -> list[dict]:
    return screen_activity.cart_state(_screen_events(db, customer, ("added_to_cart", "removed_from_cart", "bought")), now())


def screen_wishlist(db: Session, customer: Customer) -> list[dict]:
    seen: dict[str, dict] = {}
    for e in sorted(_screen_events(db, customer, ("wishlisted",)), key=lambda e: e.at):
        if e.status != "rejected":
            seen[screen_activity.product_key(e.name, e.merchant)] = {
                "detection_id": e.id, "name": e.name, "merchant": e.merchant, "price": e.price, "currency": e.currency,
                "created_at": e.at.isoformat()}
    return sorted(seen.values(), key=lambda r: r["created_at"], reverse=True)


def screen_transaction_dict(t: ScreenTransaction) -> dict:
    return {"id": t.id, "detection_id": t.detection_id, "kind": t.kind, "merchant": t.merchant,
            "description": t.description, "category": t.category, "quantity": t.quantity, "amount": str(t.amount),
            "currency": t.currency, "status": t.status, "confirmation_source": t.confirmation_source,
            "confidence": t.confidence, "order_reference": t.order_reference, "occurred_at": t.occurred_at.isoformat()}


def screen_transactions(db: Session, customer: Customer, *, kind: str | None = None, limit: int = 50,
                        before_id: int | None = None) -> list[dict]:
    stmt = select(ScreenTransaction).where(ScreenTransaction.customer_id == customer.id)
    if kind:
        stmt = stmt.where(ScreenTransaction.kind == kind)
    if before_id:
        stmt = stmt.where(ScreenTransaction.id < before_id)
    return [screen_transaction_dict(t) for t in db.scalars(stmt.order_by(ScreenTransaction.occurred_at.desc(),
                                                                         ScreenTransaction.id.desc()).limit(limit))]


def set_transaction_status(db: Session, customer: Customer, tx_id: int, status: str) -> dict | None:
    """Refund / cancel (excluded from spending) or confirm a pending payment."""
    t = db.get(ScreenTransaction, tx_id)
    if t is None or t.customer_id != customer.id:
        return None
    if status not in ("confirmed", "cancelled", "refunded"):
        raise ValueError("Unknown status")
    t.status = status
    t.updated_at = now()
    if t.detection_id and (d := db.get(ScreenDetection, t.detection_id)) is not None and status == "confirmed":
        d.status, d.resolved_at = "confirmed", now()
    db.commit()
    return screen_transaction_dict(t)


def refresh_recurring_expenses(db: Session, customer: Customer) -> list[dict]:
    """Recomputes recurring payments from CONFIRMED ledger rows; the customer's confirm/dismiss decision is kept."""
    txs = db.scalars(select(ScreenTransaction).where(ScreenTransaction.customer_id == customer.id,
                                                     ScreenTransaction.status == "confirmed"))
    found = recurring_expenses_engine.detect(
        [recurring_expenses_engine.Txn(t.id, t.kind, t.merchant, t.description, t.amount, t.currency,
                                       t.occurred_at.date(), t.category) for t in txs], now().date())
    existing = {(r.group_key, r.currency): r for r in db.scalars(
        select(RecurringExpense).where(RecurringExpense.customer_id == customer.id))}
    keep = set()
    for f in found:
        k = (f["group_key"], f["currency"])
        keep.add(k)
        row = existing.get(k) or RecurringExpense(customer_id=customer.id, group_key=f["group_key"], currency=f["currency"])
        for col in ("merchant", "expense_name", "category", "amount", "billing_interval", "interval_days",
                    "estimated_next_payment", "last_payment_date", "occurrence_count", "confidence", "detection_status",
                    "evidence"):
            setattr(row, col, f[col])
        row.evidence = {**f["evidence"], "confidence_label": f["confidence_label"]}
        row.updated_at = now()
        db.add(row)
    for k, row in existing.items():
        if k not in keep and row.user_decision != "confirmed":
            db.delete(row)  # the pattern no longer holds (e.g. a payment was refunded)
    db.commit()
    rows = db.scalars(select(RecurringExpense).where(RecurringExpense.customer_id == customer.id)
                      .order_by(RecurringExpense.confidence.desc()))
    return [recurring_expense_dict(r) for r in rows]


def recurring_expense_dict(r: RecurringExpense) -> dict:
    return {"id": r.id, "merchant": r.merchant, "expense_name": r.expense_name, "category": r.category,
            "amount": str(r.amount), "currency": r.currency, "billing_interval": r.billing_interval,
            "interval_days": r.interval_days, "estimated_next_payment": r.estimated_next_payment,
            "last_payment_date": r.last_payment_date, "occurrence_count": r.occurrence_count,
            "confidence": r.confidence, "confidence_label": (r.evidence or {}).get("confidence_label"),
            "detection_status": r.detection_status, "user_decision": r.user_decision, "evidence": r.evidence}


def decide_recurring_expense(db: Session, customer: Customer, rec_id: int, decision: str) -> dict | None:
    r = db.get(RecurringExpense, rec_id)
    if r is None or r.customer_id != customer.id:
        return None
    if decision not in ("confirmed", "dismissed"):
        raise ValueError("Unknown decision")
    r.user_decision = decision
    r.updated_at = now()
    db.commit()
    return recurring_expense_dict(r)


def _values_by_currency(items: list[dict], price_key: str, qty_key: str | None = None) -> dict[str, Decimal]:
    out: dict[str, Decimal] = defaultdict(Decimal)
    for i in items:
        if i.get(price_key) is not None:
            out[i.get("currency") or "INR"] += Decimal(i[price_key]) * (i.get(qty_key) or 1 if qty_key else 1)
    return dict(out)


def screen_expenses(db: Session, customer: Customer, month: date | None = None) -> dict:
    recurring = refresh_recurring_expenses(db, customer)
    txs = [expenses_engine.Tx(t.id, t.kind, t.status, t.merchant, t.category, t.amount, t.currency, t.occurred_at.date())
           for t in db.scalars(select(ScreenTransaction).where(ScreenTransaction.customer_id == customer.id))]
    cart = [c for c in screen_cart(db, customer) if c["status"] == "ACTIVE"]
    summary = expenses_engine.summarize(
        txs, month or now().date(), now().date(), cart=_values_by_currency(cart, "unit_price", "quantity"),
        wishlist=_values_by_currency(screen_wishlist(db, customer), "price"), recurring=recurring)
    summary["recurring"] = recurring
    return summary


def screen_insights(db: Session, customer: Customer, settings: Settings) -> dict:
    summary = screen_expenses(db, customer)
    facts = expenses_engine.insight_facts(summary, summary["recurring"])
    insights, source = insights_engine.generate(facts, settings.gemini_api_key, settings.gemini_model) if facts else ([], "template")
    return {"insights": insights, "source": source, "month": summary["month"]}


def screen_overview(db: Session, customer: Customer) -> dict:
    """Everything the desktop panel and /dashboard need at a glance (one call, polled while open)."""
    summary = screen_expenses(db, customer)
    cur = summary["primary_currency"]
    pending = recent_screen_detections(db, customer, limit=10, status="pending_confirmation")
    recurring_to_review = [r for r in summary["recurring"] if r["user_decision"] is None]  # needs the customer's OK
    latest = db.scalar(select(func.max(ScreenDetection.id)).where(ScreenDetection.customer_id == customer.id))
    return {"month": summary["month"], "currency": cur, "this_month": summary["currencies"][cur],
            "pending_confirmations": pending, "recurring_to_review": recurring_to_review[:5],
            "recent": recent_screen_detections(db, customer, limit=8), "latest_detection_id": latest}

# ---------------------------------------------------------------- chat
def search_products(db: Session, query: str, limit: int = 6) -> list[dict]:
    """Every word must match the name, brand, category or category group."""
    words = [w for w in query.lower().split() if len(w) > 1][:6]
    if not words:
        return []
    stmt = select(Product).join(ProductCategory).where(and_(*[
        or_(func.lower(Product.name).like(f"%{w}%"), func.lower(Product.brand).like(f"%{w}%"),
            func.lower(ProductCategory.name).like(f"%{w}%"), func.lower(ProductCategory.group).like(f"%{w}%"))
        for w in words
    ]))
    return [product_dict(p) for p in db.scalars(stmt.order_by(Product.rating.desc(), Product.id).limit(limit))]


def shopping_history_picks(db: Session, customer: Customer, limit: int = 4) -> list[dict]:
    """Real products from the customer's own history, most actionable first, each with a real link:
    still in a cart → due for a restock → looked at recently → bought before. Never invented: every pick is a product
    the customer put in a cart, bought, or viewed (on ShopWise or, via screen recording, on another site)."""
    picks: list[dict] = []
    seen: set[str] = set()

    def add(name, *, reason, kind, price=None, currency="INR", merchant=None, site=None, product_url=None):
        key = " ".join(name.lower().split())
        if key in seen or len(picks) >= limit:
            return
        seen.add(key)
        picks.append({"name": name, "price": str(price) if price is not None else None, "currency": currency or "INR",
                      "merchant": merchant, "reason": reason, "kind": kind,
                      **shopping_links.shopping_link(name, site=site, product_url=product_url)})

    detections = {d.id: d for d in db.scalars(select(ScreenDetection).where(
        ScreenDetection.customer_id == customer.id, ScreenDetection.status != "rejected"))}
    # 1. Still in a cart (screen-recorded carts on other sites, then the ShopWise cart)
    for c in screen_cart(db, customer):
        if c["status"] == "ACTIVE":
            d = detections.get(c["detection_id"])
            add(c["name"], reason=f"Still in your cart at {c['merchant'] or 'another shop'}", kind="in_cart",
                price=c["unit_price"], currency=c["currency"], merchant=c["merchant"], site=d.site if d else None,
                product_url=d.product_url if d else None)
    for item in db.scalars(select(CartItem).where(CartItem.customer_id == customer.id).order_by(CartItem.added_at.desc())):
        add(item.product.name, reason="Still in your ShopWise cart", kind="in_cart", price=item.product.price)
    # 2. Due for a restock (confirmed or likely buying rhythm, expected within two weeks or overdue)
    soon = now() + timedelta(days=14)
    for r in recurring_view(db, customer):
        nxt = r.get("next_expected_at")
        if r["classification"] in ("confirmed", "likely") and nxt and datetime.fromisoformat(nxt) <= soon:
            days = round(r["median_interval_days"]) if r.get("median_interval_days") else None
            add(r["product"]["name"], kind="restock", price=r["product"]["price"],
                reason=f"You buy this about every {days} days; due {datetime.fromisoformat(nxt).date().isoformat()}" if days
                else "Due for a restock")
    # 3. Real products looked at recently on other sites (not bought)
    recent = now() - timedelta(days=14)
    for d in sorted(detections.values(), key=lambda d: d.created_at, reverse=True):
        if d.action in ("viewed", "wishlisted") and d.created_at >= recent:
            add(d.detected_name, reason=f"You {'saved' if d.action == 'wishlisted' else 'looked at'} this on {d.merchant or d.site or 'another site'}",
                kind="viewed", price=d.detected_price, currency=d.currency, merchant=d.merchant, site=d.site, product_url=d.product_url)
    # 4. Bought before (confirmed purchases)
    for d in sorted(detections.values(), key=lambda d: d.created_at, reverse=True):
        if d.action == "bought" and d.status == "confirmed":
            add(d.detected_name, reason=f"You bought this on {d.merchant or d.site or 'another site'}", kind="bought_before",
                price=d.detected_price, currency=d.currency, merchant=d.merchant, site=d.site, product_url=d.product_url)
    return picks


def chat(db: Session, customer: Customer, settings: Settings, exp: Experimentation, message: str) -> dict:
    """Answers one chat message from the customer's own data. Read-only: it records no browsing events."""
    intent, query = chat_engine.classify(message)
    data: dict = {}
    web_pending = False
    if intent == "recommend":
        history = shopping_history_picks(db, customer)
        data = {**recommendations(db, customer, settings, exp, limit=4), "history": history}
        # Real-world picks from Gemini + Google Search are slow (~10 s the first time), so the client fetches them
        # afterwards from GET /chat/web-picks, which answers from a 6-hour cache when it can.
        web_pending = bool(settings.gemini_api_key)
    elif intent == "interests":
        data = {**profile_summary(refresh_profile(db, customer, settings)),
                "personalization_enabled": customer.personalization_enabled}
    elif intent == "recurring":
        data = {"rows": recurring_view(db, customer)}
    elif intent == "budget":
        latest = db.scalar(select(BudgetPrediction).where(BudgetPrediction.customer_id == customer.id,
                                                          BudgetPrediction.status == "completed")
                           .order_by(BudgetPrediction.created_at.desc()).limit(1))
        pref = db.get(BudgetPreference, customer.id)
        data = {"prediction": prediction_dict(db, latest) if latest else None,
                "monthly_budget": str(pref.monthly_budget) if pref and pref.monthly_budget else None}
    elif intent == "cart":
        data = cart_view(db, customer)
    elif intent == "activity":
        data = {"rows": recent_screen_detections(db, customer, limit=50)}
    elif intent == "search" and query:
        data = {"products": search_products(db, query)}
    reply = chat_engine.compose(intent, data, query)
    reply["text"], reply["source"] = chat_engine.rephrase(message, reply["text"], settings.gemini_api_key, settings.gemini_model)
    reply["intent"] = intent
    reply["web_pending"] = web_pending
    return reply


# Gemini web picks are cached per customer and per what they're based on, for 6 hours.
_WEB_CACHE: dict[tuple, tuple[datetime, dict]] = {}
WEB_CACHE_TTL = timedelta(hours=6)


def _web_key(customer: Customer, history: list[dict], profile: dict) -> tuple:
    seeds = tuple(h["name"] for h in history)
    interests = tuple(profile.get("primary", []) + profile.get("secondary", [])) if customer.personalization_enabled else ()
    return (customer.id, seeds, interests)


def _web_cache_get(key: tuple) -> dict | None:
    hit = _WEB_CACHE.get(key)
    return hit[1] if hit and now() - hit[0] < WEB_CACHE_TTL else None


def chat_web_picks(db: Session, customer: Customer, settings: Settings) -> dict:
    """Real-world products found by Gemini with Google Search: related to the customer's carts and purchases, or popular
    right now in their interest categories. Returns a chat reply (no prices; sources included)."""
    history = shopping_history_picks(db, customer)
    profile = profile_summary(refresh_profile(db, customer, settings))
    key = _web_key(customer, history, profile)
    result = _web_cache_get(key)
    if result is None:
        result = web_picks.find(list(key[1]), list(key[2]), settings.gemini_api_key, settings.gemini_model)
        if result["picks"]:
            _WEB_CACHE[key] = (now(), result)
    if not result["picks"]:
        return {"text": "", "links": [], "sources": [], "source": "none"}
    text = ("I also searched the web for products that go with your recent items:" if history
            else "Popular right now on the web:")
    return {"text": text, "links": result["picks"], "sources": result["sources"], "source": "gemini_search"}


# ---------------------------------------------------------------- opt-in training samples (screen recording)
def ml_consent(customer: Customer) -> dict:
    return {"level": customer.ml_consent, "updated_at": customer.ml_consent_at.isoformat() if customer.ml_consent_at else None,
            "levels": list(ml_samples_engine.CONSENT_LEVELS)}


def set_ml_consent(db: Session, customer: Customer, level: str) -> dict:
    """Off deletes every sample; going down to text-only deletes the stored screenshots."""
    if level not in ml_samples_engine.CONSENT_LEVELS:
        raise ValueError("Unknown consent level")
    deleted = 0
    if level == "off":
        deleted = db.execute(delete(ScreenMlSample).where(ScreenMlSample.customer_id == customer.id)).rowcount or 0
    elif level == "text":
        for smp in db.scalars(select(ScreenMlSample).where(ScreenMlSample.customer_id == customer.id,
                                                           ScreenMlSample.screenshot_jpeg.is_not(None))):
            smp.screenshot_jpeg, smp.screenshot_width, smp.screenshot_height = None, None, None
            smp.consent_level = "text"
    customer.ml_consent, customer.ml_consent_at = level, now()
    db.commit()
    return {**ml_consent(customer), "deleted_samples": deleted}


def record_ml_sample(db: Session, customer: Customer, *, detection_id: int, detector: str, lines: list[dict],
                     screenshot: bytes | None) -> dict:
    """One training sample for a saved shopping action. Raises LookupError (no such detection) or SampleRefused."""
    d = db.get(ScreenDetection, detection_id)
    if d is None or d.customer_id != customer.id:
        raise LookupError("Detection not found")
    clean = ml_samples_engine.check_sample(consent=customer.ml_consent, action=d.action, lines=lines, screenshot=screenshot)
    existing = db.scalar(select(ScreenMlSample).where(ScreenMlSample.detection_id == d.id))
    if existing is not None:
        return {**ml_sample_dict(existing), "duplicate": True}
    size = ml_samples_engine.jpeg_size(screenshot) if screenshot else None
    smp = ScreenMlSample(
        customer_id=customer.id, detection_id=d.id, detector=detector[:64], predicted_action=d.action,
        predicted_activity=ml_samples_engine.ACTIVITY[d.action], detection_confidence=d.detection_confidence,
        extraction_confidence=d.extraction_confidence,
        predicted={"name": d.detected_name, "price": str(d.detected_price) if d.detected_price is not None else None,
                   "currency": d.currency, "quantity": d.quantity, "site": d.site, "merchant": d.merchant},
        ocr_lines=clean, screenshot_jpeg=screenshot, screenshot_width=size[0] if size else None,
        screenshot_height=size[1] if size else None, consent_level=customer.ml_consent)
    db.add(smp)
    db.flush()
    if d.resolved_at is not None:  # the customer answered before the sample arrived: apply that answer now
        decision = ("not_purchased" if d.status == "rejected" else
                    "added_to_cart" if d.action == "added_to_cart" else "confirm_purchase" if d.status == "confirmed" else None)
        if decision:
            _label_ml_sample(db, d, decision)
    db.commit()
    db.refresh(smp)
    return {**ml_sample_dict(smp), "duplicate": False}


def _label_ml_sample(db: Session, d: ScreenDetection, decision: str) -> None:
    smp = db.scalar(select(ScreenMlSample).where(ScreenMlSample.detection_id == d.id))
    if smp is None:
        return
    lab = ml_samples_engine.label_from_resolution(smp.predicted_action, decision, d.action)
    for k, v in lab.items():
        setattr(smp, k, v)
    smp.verified_at = now() if lab["label_status"] != "unverified" else None


def ml_sample_dict(smp: ScreenMlSample) -> dict:
    return {"id": smp.id, "detection_id": smp.detection_id, "detector": smp.detector, "predicted_action": smp.predicted_action,
            "predicted_activity": smp.predicted_activity, "predicted": smp.predicted, "has_screenshot": smp.screenshot_jpeg is not None,
            "lines": len(smp.ocr_lines or []), "consent_level": smp.consent_level, "label_status": smp.label_status,
            "verified_activity": smp.verified_activity, "is_correct": smp.is_correct,
            "verification_source": smp.verification_source, "created_at": smp.created_at.isoformat()}


def list_ml_samples(db: Session, customer: Customer, limit: int = 50) -> dict:
    rows = db.scalars(select(ScreenMlSample).where(ScreenMlSample.customer_id == customer.id)
                      .order_by(ScreenMlSample.created_at.desc()).limit(limit)).all()
    total = db.scalar(select(func.count()).select_from(ScreenMlSample).where(ScreenMlSample.customer_id == customer.id))
    return {"total": total, "samples": [ml_sample_dict(r) for r in rows], **ml_consent(customer)}


def delete_ml_samples(db: Session, customer: Customer, sample_id: int | None = None) -> int:
    q = delete(ScreenMlSample).where(ScreenMlSample.customer_id == customer.id)
    if sample_id is not None:
        q = q.where(ScreenMlSample.id == sample_id)
    n = db.execute(q).rowcount or 0
    db.commit()
    return n


def admin_ml_sample_stats(db: Session) -> dict:
    """Counts only (no text, no images): how much opt-in training data exists and how much of it is labelled."""
    rows = db.execute(select(ScreenMlSample.predicted_activity, ScreenMlSample.label_status, ScreenMlSample.is_correct,
                             func.count(), func.count(ScreenMlSample.screenshot_jpeg))
                      .group_by(ScreenMlSample.predicted_activity, ScreenMlSample.label_status, ScreenMlSample.is_correct)).all()
    by_activity: dict[str, dict] = {}
    for activity, status, correct, n, shots in rows:
        a = by_activity.setdefault(activity, {"total": 0, "verified": 0, "rejected": 0, "unverified": 0, "correct": 0, "with_screenshot": 0})
        a["total"] += n
        a[status] += n
        a["with_screenshot"] += shots
        if correct:
            a["correct"] += n
    customers = db.scalar(select(func.count(func.distinct(ScreenMlSample.customer_id))))
    return {"customers": customers, "by_predicted_activity": by_activity,
            "total": sum(a["total"] for a in by_activity.values()),
            "note": "Only verified samples are ground truth. Unverified predictions are never used as labels."}


# ---------------------------------------------------------------- purchase-driven personal catalogue
INVALID_TX = ("refunded", "cancelled")
SOURCE_LABEL = {"checkout": "ShopWise checkout", "seed_demo": "Demo purchase history", "simulated": "Simulated purchase",
                "screen": "Purchase confirmed from screen recording"}


def _invalidated_purchase_ids(db: Session, customer: Customer) -> set[int]:
    """Purchase lines whose screen transaction was later refunded or cancelled: no longer purchase evidence."""
    rows = db.execute(select(ScreenDetection.purchase_id).join(ScreenTransaction, ScreenTransaction.detection_id == ScreenDetection.id)
                      .where(ScreenDetection.customer_id == customer.id, ScreenDetection.purchase_id.is_not(None),
                             ScreenTransaction.status.in_(INVALID_TX)))
    return {r[0] for r in rows}


def purchase_evidence(db: Session, customer: Customer) -> list[catalogue_engine.Evidence]:
    """Confirmed purchases only: purchase_history lines (minus refunded / cancelled ones) and confirmed screen ledger
    purchases that matched no catalogue product (their category still counts, from the existing category matcher).
    Views, carts, wishlists, checkouts, pending detections and predictions are never evidence."""
    invalid = _invalidated_purchase_ids(db, customer)
    out = [catalogue_engine.Evidence(category_slug=p.product.category.slug, name=p.product.name, purchased_at=p.purchased_at,
                                     source=p.source, product_id=p.product_id, brand=p.product.brand)
           for p in db.scalars(select(Purchase).where(Purchase.customer_id == customer.id)) if p.id not in invalid]
    unmatched = db.execute(
        select(ScreenDetection, ScreenTransaction).join(ScreenTransaction, ScreenTransaction.detection_id == ScreenDetection.id)
        .where(ScreenTransaction.customer_id == customer.id, ScreenTransaction.kind == "purchase",
               ScreenTransaction.status == "confirmed", ScreenDetection.purchase_id.is_(None), ScreenDetection.category_id.is_not(None)))
    for d, tx in unmatched:
        cat = db.get(ProductCategory, d.category_id)
        out.append(catalogue_engine.Evidence(category_slug=cat.slug if cat else None, name=d.detected_name, purchased_at=tx.occurred_at,
                                             source="screen_ledger", brand=d.brand, merchant=d.merchant))
    return out


def personal_catalogue(db: Session, customer: Customer) -> dict:
    """Recomputed on every request from the current purchase evidence, so a new confirmed purchase, a refund or a
    cancellation shows up immediately."""
    evidence = purchase_evidence(db, customer)
    products = all_products(db)
    items = [catalogue_engine.Item(p.id, p.name, p.brand, p.category.slug, p.category.name, p.category.group, tuple(p.tags),
                                   p.rating, p.rating_count) for p in products]
    built = catalogue_engine.build(evidence, items, related_map(db))
    by_id = {p.id: p for p in products}
    last_bought: dict[int, datetime] = {}
    for e in evidence:
        if e.product_id is not None and (e.product_id not in last_bought or e.purchased_at > last_bought[e.product_id]):
            last_bought[e.product_id] = e.purchased_at
    return {
        "state": "ready" if built["products"] else "empty",
        "evidence_count": len(evidence),
        "categories": built["categories"],
        "products": [{**product_dict(by_id[r["id"]]), "relevance": r["relevance"], "reason": r["reason"],
                      "last_purchased_at": last_bought[r["id"]].isoformat() if r["id"] in last_bought else None}
                     for r in built["products"]],
        "computed_at": now().isoformat(),
    }


def _money_by_currency(rows: list[tuple[Decimal, str]]) -> dict[str, str]:
    out: dict[str, Decimal] = defaultdict(Decimal)
    for amount, cur in rows:
        out[cur or "INR"] += amount
    return {k: str(budget_engine.money(v)) for k, v in out.items()}


def product_intelligence(db: Session, customer: Customer, product_id: int) -> dict | None:
    """What ShopWise observed, extracted and verified about one catalogue product, for THIS customer only.
    Screen events are linked by the catalogue product ID with a near-certain match (>= PURCHASE_MATCH_THRESHOLD):
    two similar products are never merged. Nothing is generated to fill gaps: missing values are None."""
    product = db.get(Product, product_id)
    if product is None:
        return None
    in_catalogue = any(p["id"] == product_id for p in personal_catalogue(db, customer)["products"])
    detections = list(db.scalars(select(ScreenDetection).where(
        ScreenDetection.customer_id == customer.id, ScreenDetection.matched_product_id == product_id,
        ScreenDetection.match_score >= PURCHASE_MATCH_THRESHOLD).order_by(ScreenDetection.created_at, ScreenDetection.id)))
    purchases = list(db.scalars(select(Purchase).where(Purchase.customer_id == customer.id, Purchase.product_id == product_id)
                                .order_by(Purchase.purchased_at)))
    wishlisted = db.scalar(select(WishlistItem.id).where(WishlistItem.customer_id == customer.id, WishlistItem.product_id == product_id))
    if not in_catalogue and not detections and not purchases and wishlisted is None:
        return None  # not this customer's product: nothing to show (and nothing about anyone else)
    invalid = _invalidated_purchase_ids(db, customer)
    ledger = {t.detection_id: t for t in db.scalars(select(ScreenTransaction).where(
        ScreenTransaction.customer_id == customer.id, ScreenTransaction.detection_id.in_([d.id for d in detections] or [-1])))}
    samples = {smp.detection_id: smp for smp in db.scalars(select(ScreenMlSample).where(
        ScreenMlSample.customer_id == customer.id, ScreenMlSample.detection_id.in_([d.id for d in detections] or [-1])))}
    detection_purchase = {d.purchase_id for d in detections if d.purchase_id}

    timeline = []
    for d in detections:
        tx, smp = ledger.get(d.id), samples.get(d.id)
        automatic = d.source in ("desktop_ocr", "browser_ocr")
        timeline.append({
            "at": d.created_at.isoformat(), "kind": "screen", "action": d.action, "status": d.status, "detection_id": d.id,
            "name_read": d.detected_name, "price_read": str(d.detected_price) if d.detected_price is not None else None,
            "currency": d.currency, "quantity": d.quantity, "site": d.site, "merchant": d.merchant, "product_url": d.product_url,
            "order_reference": d.order_reference,
            "evidence": {
                "ai_detected": {"detector": smp.detector if smp else ("screen-activity/rules-ocr" if automatic else None),
                                "source": d.source, "detection_confidence": d.detection_confidence,
                                "extraction_confidence": d.extraction_confidence, "match_score": d.match_score,
                                "detected_at": d.created_at.isoformat()} if automatic else None,
                "customer_confirmed": {"how": "entered by the customer" if d.source == "user" else "confirmed in the assistant",
                                       "at": (d.resolved_at or d.created_at).isoformat()}
                if (d.source == "user" or (tx is not None and tx.confirmation_source == "user_confirmed")) else None,
                "transaction": {"status": tx.status, "amount": str(tx.amount), "currency": tx.currency,
                                "order_reference": tx.order_reference, "confirmation_source": tx.confirmation_source,
                                "verified": tx.status == "confirmed" and bool(tx.order_reference)} if tx else None,
                "screenshot_sample_id": smp.id if (smp is not None and smp.screenshot_jpeg is not None) else None,
            },
        })
    for p in purchases:
        if p.id in detection_purchase:
            continue  # already on the timeline as the screen event that created it
        timeline.append({"at": p.purchased_at.isoformat(), "kind": "purchase", "action": "bought", "status": "confirmed",
                         "purchase_id": p.id, "source": p.source, "source_label": SOURCE_LABEL.get(p.source, p.source),
                         "quantity": p.quantity, "unit_price": str(p.unit_price), "currency": "INR",
                         "order_reference": p.order_id, "refunded_or_cancelled": p.id in invalid})
    timeline.sort(key=lambda e: e["at"])

    # Confirmed purchases: purchase lines not refunded / cancelled. A screen purchase's amount is the confirmed
    # ledger amount; other lines are quantity x unit price (INR). Currencies are never mixed.
    valid = [p for p in purchases if p.id not in invalid]
    tx_by_purchase = {d.purchase_id: ledger.get(d.id) for d in detections if d.purchase_id}
    spend: list[tuple[Decimal, str]] = []
    for p in valid:
        tx = tx_by_purchase.get(p.id)
        spend.append((tx.amount, tx.currency) if tx is not None and tx.status == "confirmed" else (p.unit_price * p.quantity, "INR"))
    dates = sorted(p.purchased_at for p in valid)
    frequency = None
    if len(dates) >= 2:
        gaps = [(b - a).total_seconds() / 86400 for a, b in zip(dates, dates[1:])]
        frequency = {"median_days_between": round(statistics.median(gaps), 1), "purchases": len(dates)}
    count = Counter(d.action for d in detections if d.status != "rejected")
    prices = [{"at": d.created_at.isoformat(), "price": str(d.detected_price), "currency": d.currency,
               "how": "entered by the customer" if d.source == "user" else "read from the screen"}
              for d in detections if d.detected_price is not None and d.status != "rejected"]
    statuses = [{"purchase_id": p.id, "status": "refunded_or_cancelled" if p.id in invalid else "confirmed",
                 "at": p.purchased_at.isoformat()} for p in purchases]
    tx_status = {t.status for t in ledger.values()}

    sites = sorted({d.site for d in detections if d.site})
    merchants = sorted({d.merchant for d in detections if d.merchant})
    urls = sorted({d.product_url for d in detections if d.product_url})
    return {
        "product": product_dict(product),
        "identity": {"name": product.name, "brand": product.brand, "category": product.category.name,
                     "group": product.category.group, "merchants": merchants, "sites": sites, "product_urls": urls,
                     "names_read": sorted({d.detected_name for d in detections})},
        "in_catalogue": in_catalogue,
        "summary": {
            "confirmed_purchases": len(valid),
            "confirmed_spending": _money_by_currency(spend),
            "last_confirmed_purchase": dates[-1].isoformat() if dates else None,
            "status": ("refunded" if "refunded" in tx_status and not valid else "cancelled" if "cancelled" in tx_status and not valid
                       else "purchased" if valid else "awaiting_confirmation" if any(d.status == "pending_confirmation" for d in detections)
                       else "not_purchased"),
            "purchase_statuses": statuses,
        },
        "insights": {
            "views": count["viewed"], "added_to_cart": count["added_to_cart"], "removed_from_cart": count["removed_from_cart"],
            "wishlisted": count["wishlisted"], "checkouts_started": count["checkout_started"],
            "purchase_frequency": frequency,  # None with fewer than two confirmed purchases
            "recorded_prices": prices,
        },
        "timeline": timeline,
    }


def product_screenshot(db: Session, customer: Customer, sample_id: int) -> bytes | None:
    """A consented, stored screenshot (consent level text_and_screenshot) of THIS customer only."""
    smp = db.get(ScreenMlSample, sample_id)
    if smp is None or smp.customer_id != customer.id or smp.screenshot_jpeg is None or smp.consent_level != "text_and_screenshot":
        return None
    return smp.screenshot_jpeg


# ---------------------------------------------------------------- budget intelligence (planning over confirmed spending)
def _pref(db: Session, customer: Customer) -> BudgetPreference:
    pref = db.get(BudgetPreference, customer.id)
    if pref is None:
        pref = BudgetPreference(customer_id=customer.id, category_limits={}, allocations={}, alert_thresholds=[70, 90, 100],
                                category_overrides={}, acknowledged_alerts=[], estimate_decisions={}, saved_scenarios=[])
        db.add(pref)
        db.flush()
    return pref


def actual_transactions(db: Session, customer: Customer, overrides: dict | None = None) -> list[bi.Txn]:
    """ACTUAL spending, one row per real money movement:
    * confirmed screen ledger rows (purchases, subscriptions, payments); refunded / cancelled / pending never count;
    * purchase_history lines (ShopWise checkouts, demo history), except those already in the ledger (a screen purchase
      that matched a catalogue product is in both: counted once, from the ledger) and except lines whose screen
      transaction was refunded or cancelled.
    Views, searches, carts, wishlists, checkouts and predictions are not here at all."""
    overrides = overrides or {}
    recurring_tx = set()
    for r in db.scalars(select(RecurringExpense).where(RecurringExpense.customer_id == customer.id)):
        if r.user_decision != "dismissed":
            recurring_tx |= {p.get("transaction_id") for p in (r.evidence or {}).get("payments", [])}
    out: list[bi.Txn] = []
    in_ledger: set[int] = set()
    rows = db.execute(select(ScreenTransaction, ScreenDetection).outerjoin(ScreenDetection, ScreenDetection.id == ScreenTransaction.detection_id)
                      .where(ScreenTransaction.customer_id == customer.id))
    for t, d in rows:
        if d is not None and d.purchase_id:
            in_ledger.add(d.purchase_id)
        if t.status != "confirmed":
            continue
        key = f"ledger:{t.id}"
        slug = None
        if d is not None and d.matched_product_id and d.match_score >= PURCHASE_MATCH_THRESHOLD and d.matched_product:
            slug = d.matched_product.category.slug
        elif d is not None and d.category_id:
            cat = db.get(ProductCategory, d.category_id)
            slug = cat.slug if cat else None
        category, basis = bi.classify(slug=slug, group=t.category, kind=t.kind, override=overrides.get(key))
        unit = (t.amount / t.quantity) if t.kind == "purchase" and t.quantity else None
        out.append(bi.Txn(key, t.occurred_at.date(), t.amount, t.currency, category, basis, t.kind, t.description, t.merchant,
                          d.matched_product_id if (d is not None and d.match_score >= PURCHASE_MATCH_THRESHOLD) else None,
                          t.quantity, unit, t.id in recurring_tx))
    invalid = _invalidated_purchase_ids(db, customer)
    for p in db.scalars(select(Purchase).where(Purchase.customer_id == customer.id)):
        if p.id in in_ledger or p.id in invalid:
            continue
        key = f"purchase:{p.id}"
        category, basis = bi.classify(slug=p.product.category.slug, group=p.product.category.group, kind="purchase",
                                      override=overrides.get(key))
        out.append(bi.Txn(key, p.purchased_at.date(), bi.money(p.unit_price * p.quantity), "INR", category, basis, "purchase",
                          p.product.name, SOURCE_LABEL.get(p.source, p.source), p.product_id, p.quantity, p.unit_price))
    return sorted(out, key=lambda t: (t.day, t.key))


def _tracking_start(db: Session, customer: Customer, txns: list[bi.Txn]) -> date | None:
    """When ShopWise started recording this customer's spending: the earliest transaction or screen record. Months
    before it have no data (not zero spending)."""
    first_det = db.scalar(select(func.min(ScreenDetection.created_at)).where(ScreenDetection.customer_id == customer.id))
    days = [t.day for t in txns] + ([first_det.date()] if first_det else [])
    return min(days) if days else None


def _upcoming(db: Session, customer: Customer, today: date, decisions: dict) -> list[dict]:
    """Upcoming ESTIMATED expenses (never actual): confirmed/likely recurring payments in the next 45 days and
    replenishment estimates from recurring purchase patterns. Each carries its confidence and the customer's decision."""
    out = []
    for r in refresh_recurring_expenses(db, customer):
        if r["user_decision"] == "dismissed" or not r["estimated_next_payment"]:
            continue
        if r["detection_status"] != "likely" and r["user_decision"] != "confirmed":
            continue
        when = r["estimated_next_payment"]
        if today <= when <= today + timedelta(days=45):
            key = f"recurring:{r['id']}:{when.isoformat()}"
            out.append({"key": key, "kind": "recurring", "name": r["expense_name"], "merchant": r["merchant"],
                        "date": when.isoformat(), "amount": r["amount"], "currency": r["currency"],
                        "confidence": r["confidence"], "status": "confirmed recurring" if r["user_decision"] == "confirmed" else "likely recurring",
                        "monthly_equivalent": str(recurring_expenses_engine.monthly_equivalent(Decimal(r["amount"]), r["interval_days"])),
                        "decision": decisions.get(key)})
    for product, pattern in detect_patterns(db, customer.id, now()):
        if pattern.classification not in ("likely", "confirmed") or not pattern.next_expected_at:
            continue
        when = max(pattern.next_expected_at.date(), today)
        if when > today + timedelta(days=45):
            continue
        price = pattern.last_unit_price if pattern.last_unit_price else product.price
        qty = pattern.median_quantity
        key = f"replenish:{product.id}:{when.isoformat()[:7]}"
        out.append({"key": key, "kind": "replenishment", "name": product.name, "merchant": None, "date": when.isoformat(),
                    "quantity": qty, "amount": str(bi.money(Decimal(str(price)) * Decimal(str(qty)))), "currency": "INR",
                    "confidence": pattern.confidence, "status": f"{pattern.classification} repeat purchase",
                    "category": bi.classify(slug=product.category.slug, group=product.category.group, kind="purchase")[0],
                    "decision": decisions.get(key)})
    return sorted(out, key=lambda u: u["date"])


def budget_intelligence(db: Session, customer: Customer, today: date | None = None) -> dict:
    today = today or now().date()
    pref = _pref(db, customer)
    txns = actual_transactions(db, customer, pref.category_overrides or {})
    start = _tracking_start(db, customer, txns)
    currencies = sorted({t.currency for t in txns}) or ["INR"]
    primary = "INR" if "INR" in currencies else currencies[0]
    mine = [t for t in txns if t.currency == primary]
    hist = bi.history(mine, primary, start, today)
    full = hist.pop("_full_series")
    one_off = bi.one_off_keys(mine)
    full_months = [m["month"] for m in full]
    base_totals = []
    for m in full:
        m1 = bi.add_months(m["month"], 1)
        base_totals.append(sum((t.amount for t in mine if m["month"] <= t.day < m1 and t.key not in one_off), bi.ZERO))
    fc = bi.forecast_total(base_totals)
    upcoming = _upcoming(db, customer, today, pref.estimate_decisions or {})
    commitments = sum((Decimal(u["monthly_equivalent"]) for u in upcoming if u["kind"] == "recurring" and u["currency"] == primary), bi.ZERO)
    cat_needs = bi.category_forecast(mine, primary, full_months, one_off)
    forecast_value = fc["value"]
    if forecast_value is not None and commitments > forecast_value:
        forecast_value = commitments  # recurring commitments are already inside history; never below them, never added twice
    needs = bi.reconcile_to(cat_needs, forecast_value) if forecast_value and cat_needs else cat_needs
    this_month = bi.month_start(today)
    actual_now: dict[str, Decimal] = defaultdict(Decimal)
    for t in mine:
        if bi.month_start(t.day) == this_month:
            actual_now[t.category] += t.amount
    budget = pref.monthly_budget
    savings = pref.savings_target or bi.ZERO
    allocations = {k: Decimal(str(v)) for k, v in (pref.allocations or {}).items()}
    avg3 = Decimal(hist["windows"]["3"]["average"]) if hist["windows"]["3"].get("available") else None
    mon = bi.monitor(month=this_month, today=today, actual_by_cat=dict(actual_now), budget=budget, allocations=allocations,
                     forecast_month=forecast_value, thresholds=list(pref.alert_thresholds or bi.DEFAULT_THRESHOLDS),
                     upcoming=upcoming, average_month=avg3, currency=primary)
    acked = set(pref.acknowledged_alerts or [])
    mon["alerts"] = [a for a in mon["alerts"] if a["key"] not in acked]
    observed = {}
    for d in db.scalars(select(ScreenDetection).where(ScreenDetection.customer_id == customer.id, ScreenDetection.detected_price.is_not(None),
                                                      ScreenDetection.match_score >= PURCHASE_MATCH_THRESHOLD, ScreenDetection.status != "rejected")
                        .order_by(ScreenDetection.created_at)):
        if d.matched_product_id:
            observed[d.matched_product_id] = {"price": str(d.detected_price), "currency": d.currency, "at": d.created_at.isoformat(),
                                              "kind": "observed on screen (not necessarily paid)"}
    split = defaultdict(Decimal)
    last_full = full_months[-1] if full_months else None
    for t in mine:
        if last_full and bi.month_start(t.day) == last_full:
            split[bi.NEED.get(t.category, "uncertain")] += t.amount
    split_total = sum(split.values(), bi.ZERO)
    db.commit()
    return {
        "currency": primary,
        "other_currencies": [c for c in currencies if c != primary],
        "today": today.isoformat(),
        "planned": {"monthly_budget": bi.s(budget), "savings_target": bi.s(savings), "allocations": {k: bi.s(v) for k, v in allocations.items()},
                    "alert_thresholds": pref.alert_thresholds, "legacy_category_limits": pref.category_limits or {}},
        "actual": {"this_month": mon["actual"], "by_category": {k: bi.s(v) for k, v in actual_now.items()}},
        "predicted": {"next_month": bi.s(forecast_value), "method": fc["method"], "confidence": fc["confidence"], "reason": fc["reason"],
                      "projected_month_end": mon["projected_month_end"], "by_category": {k: bi.s(v) for k, v in needs.items()},
                      "recurring_commitment_monthly": bi.s(commitments), "one_off_excluded": len(one_off)},
        "history": hist,
        "monitor": mon,
        "allocation_suggestion": bi.suggest_allocation(budget, savings, needs, commitments) if budget else None,
        "upcoming": upcoming,
        "price_intelligence": bi.price_intelligence(mine, observed)[:12],
        "needs_vs_wants": {"month": last_full.isoformat()[:7] if last_full else None,
                           **{k: {"total": bi.s(v), "share_pct": round(float(v / split_total * 100), 1) if split_total else None}
                              for k, v in split.items()}},
        "performance": _performance(db, customer, full, fc, base_totals),
        "categories": bi.CBS,
        "transactions": [{"key": t.key, "date": t.day.isoformat(), "name": t.name, "amount": bi.s(t.amount), "currency": t.currency,
                          "category": t.category, "basis": t.basis, "uncertain": t.basis in ("unknown", "product_group"),
                          "need": bi.NEED.get(t.category, "uncertain"), "one_off": t.key in one_off, "recurring": t.recurring}
                         for t in sorted(txns, key=lambda t: t.day, reverse=True)[:40]],
        "saved_scenarios": pref.saved_scenarios or [],
        "annual": bi.annual(mine, primary, start, today, {
            p.month: p.budget for p in db.scalars(select(ShoppingPlan).where(ShoppingPlan.customer_id == customer.id))
            if p.budget is not None} | ({this_month: budget} if budget else {})),
        "tips": bi.budget_tips(today=today, monitor_out=mon, budget=budget, allocations=allocations, full_months=len(full),
                               forecast_confidence=fc["confidence"], upcoming=upcoming, currency=primary),
    }


def _performance(db: Session, customer: Customer, full: list[dict], fc: dict, base_totals: list[Decimal]) -> dict:
    """Past complete months: the planned budget (saved shopping plan), the backtest forecast of the chosen method,
    the stored product forecast (if one was made for that month) and the actual."""
    plans = {p.month: p for p in db.scalars(select(ShoppingPlan).where(ShoppingPlan.customer_id == customer.id))}
    preds = {}
    for p in db.scalars(select(BudgetPrediction).where(BudgetPrediction.customer_id == customer.id, BudgetPrediction.status == "completed")
                        .order_by(BudgetPrediction.created_at)):
        preds[p.month] = p
    detail = {d["index"]: d for d in (fc["backtest"].get(fc["method"], {}).get("detail", []) if fc["method"] else [])}
    rows = []
    for i, m in enumerate(full):
        plan, pred = plans.get(m["month"]), preds.get(m["month"])
        actual = m["total"]
        rows.append({"month": m["month"].isoformat()[:7], "actual": bi.s(actual),
                     "planned": bi.s(plan.budget) if plan and plan.budget is not None else None,
                     "budget_variance": bi.s(actual - plan.budget) if plan and plan.budget is not None else None,
                     "backtest_forecast": str(detail[i]["predicted"]) if i in detail else None,
                     "product_forecast": bi.s(pred.total_predicted) if pred and pred.total_predicted is not None else None})
    return {"method": fc["method"], "models": {k: {kk: vv for kk, vv in v.items() if kk != "detail"} for k, v in fc["backtest"].items()},
            "months": rows,
            "note": "The method is re-chosen from this backtest every time, so it adapts as months accumulate; nothing else is trained."}


def update_budget_settings(db: Session, customer: Customer, *, monthly_budget: Decimal | None = None, savings_target: Decimal | None = None,
                           allocations: dict | None = None, alert_thresholds: list[int] | None = None, fields: set[str]) -> dict:
    pref = _pref(db, customer)
    if "monthly_budget" in fields:
        pref.monthly_budget = monthly_budget
    if "savings_target" in fields:
        pref.savings_target = savings_target
    if "allocations" in fields:
        unknown = set(allocations or {}) - set(bi.CBS)
        custom = {k for k in unknown if k.startswith("Custom: ")}
        if unknown - custom:
            raise ValueError(f"Unknown categories: {', '.join(sorted(unknown - custom))}")
        pref.allocations = {k: str(bi.money(v)) for k, v in (allocations or {}).items()}
    if "alert_thresholds" in fields:
        pref.alert_thresholds = sorted({int(t) for t in alert_thresholds or []})
    db.commit()
    return budget_intelligence(db, customer)


def set_category_override(db: Session, customer: Customer, key: str, category: str | None) -> dict:
    """The customer's own category for one of THEIR transactions; kept across recalculations."""
    if category is not None and category not in bi.CBS and not category.startswith("Custom: "):
        raise ValueError("Unknown category")
    if key not in {t.key for t in actual_transactions(db, customer)}:
        raise LookupError("Unknown transaction")
    pref = _pref(db, customer)
    ov = dict(pref.category_overrides or {})
    if category is None:
        ov.pop(key, None)
    else:
        ov[key] = category
    pref.category_overrides = ov
    db.commit()
    return budget_intelligence(db, customer)


def acknowledge_alerts(db: Session, customer: Customer, keys: list[str]) -> dict:
    pref = _pref(db, customer)
    pref.acknowledged_alerts = sorted(set(pref.acknowledged_alerts or []) | set(keys))[-500:]
    db.commit()
    return {"acknowledged": len(keys)}


def decide_estimate(db: Session, customer: Customer, key: str, decision: str, amount: Decimal | None) -> dict:
    """Accept (optionally with an edited amount) or dismiss an upcoming ESTIMATE. Accepting plans it; it never
    becomes actual spending."""
    if decision not in ("accepted", "dismissed", "reset"):
        raise ValueError("Unknown decision")
    pref = _pref(db, customer)
    d = dict(pref.estimate_decisions or {})
    if decision == "reset":
        d.pop(key, None)
    else:
        d[key] = {"decision": decision, "amount": str(bi.money(amount)) if amount is not None else None, "at": now().isoformat()}
    pref.estimate_decisions = d
    db.commit()
    return {"key": key, "decision": d.get(key)}


def budget_scenario(db: Session, customer: Customer, sc: bi.Scenario, save_as: str | None = None) -> dict:
    data = budget_intelligence(db, customer)
    needs = {k: Decimal(v) for k, v in data["predicted"]["by_category"].items()}
    budget = Decimal(data["planned"]["monthly_budget"]) if data["planned"]["monthly_budget"] else None
    result = bi.simulate(needs, budget, Decimal(data["planned"]["savings_target"] or "0"), sc)
    if save_as:
        pref = _pref(db, customer)
        pref.saved_scenarios = [*(pref.saved_scenarios or []), {"name": save_as[:80], "at": now().isoformat(), "result": result}][-20:]
        db.commit()
    return result


def budget_insights(db: Session, customer: Customer, settings: Settings) -> dict:
    """Gemini only rewords facts computed above; every number in its sentences is validated against the facts."""
    d = budget_intelligence(db, customer)
    cur = d["currency"]
    facts = []

    def add(kind: str, text: str, **numbers):
        facts.append({"id": f"bud-{len(facts) + 1}", "kind": kind, "text": text, "numbers": numbers})

    pl, mon, pr = d["planned"], d["monitor"], d["predicted"]
    fmt = (lambda v: chat_engine.inr(v)) if cur == "INR" else (lambda v: f"{cur} {v}")
    method = {"mean_3": "3-month average", "weighted_moving_average": "weighted moving average",
              "exponential_smoothing": "exponential smoothing", "last_month": "last month's spending"}
    if pl["monthly_budget"] and mon["total"]:
        t = mon["total"]
        add("budget", f"You have spent {fmt(t['actual'])} of your {fmt(t['budget'])} budget this month ({t['utilization_pct']}%), "
            f"leaving {fmt(t['remaining'])}.", actual=t["actual"], budget=t["budget"], remaining=t["remaining"], pct=t["utilization_pct"])
    if pr["projected_month_end"]:
        add("projection", f"At your usual pace, this month may end at about {fmt(pr['projected_month_end'])} "
            f"(forecast confidence {round(pr['confidence'] * 100)}%).", projected=pr["projected_month_end"], conf=round(pr["confidence"] * 100))
    if pr["next_month"]:
        add("forecast", f"Next month's spending is forecast at {fmt(pr['next_month'])}, from your {method.get(pr['method'], pr['method'])}.",
            value=pr["next_month"])
    for c in d["history"]["categories"][:2]:
        if c["share_pct"] is not None:
            add("category", f"{c['category']} is {c['share_pct']}% of your spending in complete months ({fmt(c['total'])}).",
                share=c["share_pct"], total=c["total"])
    for a in mon["alerts"][:3]:
        add("alert", a["text"])
    for p in [p for p in d["price_intelligence"] if p["significant"]][:2]:
        add("price", f"{p['name']} went from {fmt(p['previous_price'])} to {fmt(p['latest_price'])} ({p['change_pct']}%).",
            before=p["previous_price"], after=p["latest_price"], change=p["change_pct"])
    if not facts:
        return {"insights": [], "source": "template", "note": "Not enough confirmed spending to explain yet."}
    insights, source = insights_engine.generate(facts, settings.gemini_api_key, settings.gemini_model)
    return {"insights": insights, "source": source}


# ---------------------------------------------------------------- experiment 2: Shopping vs Shopping + Budget Intelligence
def budget_variant(db: Session, customer: Customer, exp: Experimentation, settings: Settings) -> dict:
    """The customer's variant, decided on the server from their customer id (never from the request).
    Not enrolled (personalisation off, experiment not running, Flagsmith unavailable): the full experience as it was
    before the experiment (B), so nothing changes for anyone until the experiment is started."""
    version = settings.budget_experiment_version
    if settings.budget_experiment_force in (SHOPPING, SHOPPING_BUDGET):
        return {"variant": settings.budget_experiment_force, "enrolled": False, "source": "forced_for_testing", "version": version}
    if not customer.personalization_enabled:
        return {"variant": SHOPPING_BUDGET, "enrolled": False, "source": "opted_out", "version": version}
    a = exp.assign_feature(settings.flagsmith_budget_feature_name, experiment_identifier(customer), control=SHOPPING,
                           variation=SHOPPING_BUDGET, default=SHOPPING_BUDGET)
    variant = a.variant if a.enrolled else SHOPPING_BUDGET
    if a.enrolled:
        seen = db.scalar(select(ExperimentEvent.id).where(
            ExperimentEvent.customer_id == customer.id, ExperimentEvent.experiment == BUDGET_EXPERIMENT_NAME,
            ExperimentEvent.event_name == "budget_exposure", ExperimentEvent.variant == variant).limit(1))
        if seen is None:  # one local exposure row per customer and variant (Flagsmith records its own $flag_exposure)
            db.add(ExperimentEvent(customer_id=customer.id, identifier=experiment_identifier(customer), variant=variant,
                                   event_name="budget_exposure", sent_to_flagsmith=False, experiment=BUDGET_EXPERIMENT_NAME,
                                   experiment_version=version))
            db.commit()
    return {"variant": variant, "enrolled": a.enrolled, "source": a.source, "version": version}


BUDGET_EXPERIMENT_NAME = "budget_intelligence_experience"


def track_budget_event(db: Session, customer: Customer, exp: Experimentation, settings: Settings, event: str,
                       value: float | None = None, product_id: int | None = None) -> dict:
    """An allow-listed event of experiment 2. The variant comes from the server; events of customers who are not
    enrolled are not counted (and never sent to Flagsmith)."""
    if event not in BUDGET_EVENTS or event == "budget_adherence":  # adherence is written only by the month-close job
        raise ValueError("Unknown event")
    v = budget_variant(db, customer, exp, settings)
    if not v["enrolled"]:
        return {"recorded": False, **v}
    identifier = experiment_identifier(customer)
    sent = exp.track(event, identifier, value)
    db.add(ExperimentEvent(customer_id=customer.id, identifier=identifier, variant=v["variant"], event_name=event, value=value,
                           product_id=product_id, sent_to_flagsmith=sent, experiment=BUDGET_EXPERIMENT_NAME,
                           experiment_version=v["version"]))
    db.commit()
    return {"recorded": True, **v}


def close_budget_month(db: Session, customer: Customer, exp: Experimentation, settings: Settings, month: date) -> dict | None:
    """Primary metric, written once per customer-month: 1 when a customer with an active budget ended `month` at or
    under it (confirmed spending only), else 0. Eligible: enrolled, a monthly budget set, and the month tracked (not
    'not_tracked'). Customers without a budget are not in the denominator."""
    pref = db.get(BudgetPreference, customer.id)
    if pref is None or not pref.monthly_budget:
        return None
    v = budget_variant(db, customer, exp, settings)
    if not v["enrolled"]:
        return None
    txns = [t for t in actual_transactions(db, customer, pref.category_overrides or {}) if t.currency == "INR"]
    start = _tracking_start(db, customer, txns)
    if bi.coverage(month, start, bi.add_months(month, 1)) == "not_tracked":
        return None
    exists = db.scalar(select(ExperimentEvent.id).where(
        ExperimentEvent.customer_id == customer.id, ExperimentEvent.experiment == BUDGET_EXPERIMENT_NAME,
        ExperimentEvent.event_name == "budget_adherence", ExperimentEvent.experiment_version == month.isoformat()[:7]))
    if exists:
        return None
    m1 = bi.add_months(month, 1)
    spent = sum((t.amount for t in txns if month <= t.day < m1), bi.ZERO)
    adhered = 1.0 if spent <= pref.monthly_budget else 0.0
    identifier = experiment_identifier(customer)
    sent = exp.track("budget_adherence", identifier, adhered)
    # experiment_version holds the closed month here, so a month is never counted twice.
    db.add(ExperimentEvent(customer_id=customer.id, identifier=identifier, variant=v["variant"], event_name="budget_adherence",
                           value=adhered, sent_to_flagsmith=sent, experiment=BUDGET_EXPERIMENT_NAME,
                           experiment_version=month.isoformat()[:7]))
    db.commit()
    return {"month": month.isoformat()[:7], "spent": bi.s(spent), "budget": bi.s(pref.monthly_budget), "adhered": adhered}


# ---------------------------------------------------------------- favourites and related products (both variants)
def favourite_products(db: Session, customer: Customer, limit: int = 8) -> list[dict]:
    """The products this customer comes back to most, from their own activity: screen detections linked to a
    catalogue product with a near-certain match, ShopWise wishlist and confirmed purchases. Scored by action
    (bought 5, cart 3, wishlist 3, view 1) and returned with what was seen where."""
    weight = {"bought": 5, "added_to_cart": 3, "wishlisted": 3, "checkout_started": 2, "viewed": 1}
    score: dict[int, float] = defaultdict(float)
    seen: dict[int, dict] = {}
    for d in db.scalars(select(ScreenDetection).where(ScreenDetection.customer_id == customer.id, ScreenDetection.status != "rejected",
                                                      ScreenDetection.match_score >= PURCHASE_MATCH_THRESHOLD,
                                                      ScreenDetection.matched_product_id.is_not(None)).order_by(ScreenDetection.created_at)):
        score[d.matched_product_id] += weight.get(d.action, 0)
        seen[d.matched_product_id] = {"merchant": d.merchant or d.site, "price": str(d.detected_price) if d.detected_price is not None else None,
                                      "currency": d.currency, "at": d.created_at.isoformat(), "product_url": d.product_url,
                                      "site": d.site}
    invalid = _invalidated_purchase_ids(db, customer)
    for p in db.scalars(select(Purchase).where(Purchase.customer_id == customer.id)):
        if p.id not in invalid:
            score[p.product_id] += weight["bought"]
    for w in db.scalars(select(WishlistItem).where(WishlistItem.customer_id == customer.id)):
        score[w.product_id] += weight["wishlisted"]
    out = []
    for pid, sc in sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]:
        prod = db.get(Product, pid)
        if prod is None or sc <= 0:
            continue
        out.append({**product_dict(prod), "score": sc, "last_seen_on_screen": seen.get(pid)})
    return out


def related_products(db: Session, customer: Customer, settings: Settings, product_id: int, include_web: bool = False) -> dict | None:
    """Related products from real sources only, each labelled by where its price comes from:
    * catalogue: same category and the categories the catalogue lists as related, at ShopWise's catalogue price;
    * seen_on_screen: other products in those categories that THIS customer looked at on real shops, with the price
      read on screen and the exact link read (or a search link on that shop, or Google Shopping: never invented);
    * web: optional Gemini picks grounded in Google Search, with search links and no prices."""
    prod = db.get(Product, product_id)
    if prod is None:
        return None
    rel = related_map(db).get(prod.category.slug, [])
    cats = {prod.category.slug, *rel}
    catalogue = [{**product_dict(p), "relation": "same category" if p.category.slug == prod.category.slug else "related category",
                  "price_kind": "ShopWise catalogue price"}
                 for p in all_products(db) if p.id != prod.id and p.category.slug in cats]
    catalogue.sort(key=lambda p: (p["relation"] != "same category", -p["rating"]))
    seen = []
    keys = set()
    for d in db.scalars(select(ScreenDetection).where(ScreenDetection.customer_id == customer.id, ScreenDetection.status != "rejected")
                        .order_by(ScreenDetection.created_at.desc()).limit(500)):
        cat = (d.matched_product.category.slug if (d.matched_product and d.match_score >= PURCHASE_MATCH_THRESHOLD)
               else (db.get(ProductCategory, d.category_id).slug if d.category_id else None))
        if cat not in cats or (d.matched_product_id == prod.id and d.match_score >= PURCHASE_MATCH_THRESHOLD):
            continue
        k = (d.detected_name.lower(), (d.site or "").lower())
        if k in keys:
            continue
        keys.add(k)
        link = shopping_links.shopping_link(d.detected_name, site=d.site, product_url=d.product_url)
        seen.append({"name": d.detected_name, "merchant": d.merchant or d.site, "site": d.site,
                     "price": str(d.detected_price) if d.detected_price is not None else None, "currency": d.currency,
                     "price_kind": "listed price read from your screen" if d.detected_price is not None else None,
                     "seen_at": d.created_at.isoformat(), "link": link, "image": None})
    web: list[dict] = []
    web_note = None
    if include_web:
        if settings.gemini_api_key:
            try:
                found = web_picks.find([prod.name], [prod.category.name], settings.gemini_api_key, settings.gemini_model, n=3)
                web = [{**p, "price": None, "price_kind": "not available (ShopWise never takes prices from web search)"}
                       for p in found.get("picks", [])]
                web_note = "Found by Gemini with Google Search; check the sources." if web else None
            except Exception:
                web, web_note = [], "Web search is unavailable right now."
        else:
            web_note = "Web suggestions need a Gemini key; none are shown."
    return {"product": product_dict(prod), "categories": sorted(cats), "catalogue": catalogue[:8], "seen_on_screen": seen[:8],
            "web": web, "web_note": web_note,
            "note": "ShopWise doesn't sell these products. Catalogue prices are ShopWise's demo prices; prices read from "
                    "your screen were the listed price when you saw them and may have changed."}


# ---------------------------------------------------------------- experiment 2 analytics
def _wilson(k: int, n: int) -> list[float] | None:
    if n == 0:
        return None
    z, p = 1.96, k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return [round(c - h, 4), round(c + h, 4)]


def _two_prop(k1: int, n1: int, k2: int, n2: int) -> dict:
    if min(n1, n2) < 30:
        return {"decided": False, "reason": f"Too few customers (need 30 per variant; have {n1} and {n2})."}
    p1, p2, p = k1 / n1, k2 / n2, (k1 + k2) / (n1 + n2)
    se = (p * (1 - p) * (1 / n1 + 1 / n2)) ** 0.5
    if se == 0:
        return {"decided": False, "reason": "No variation in the outcome."}
    import math
    zv = (p2 - p1) / se
    pval = math.erfc(abs(zv) / math.sqrt(2))
    return {"decided": pval < 0.05, "difference": round(p2 - p1, 4), "z": round(zv, 3), "p_value": round(pval, 4)}


def budget_experiment_analytics(db: Session, include_simulated: bool) -> dict:
    """Per variant and per population (real / demo / simulated), from the local event copy and the shared screen
    tables. Flagsmith's own results are fetched separately; nothing here declares a winner without enough data."""
    rows = db.execute(select(ExperimentEvent, Customer).join(Customer, Customer.id == ExperimentEvent.customer_id)
                      .where(ExperimentEvent.experiment == BUDGET_EXPERIMENT_NAME)).all()
    pops: dict[str, dict[str, dict]] = {}
    members: dict[tuple[str, str], set[str]] = defaultdict(set)
    for e, c in rows:
        pop = "simulated" if c.is_simulated else "demo" if c.is_demo else "real"
        if pop == "simulated" and not include_simulated:
            continue
        v = pops.setdefault(pop, {}).setdefault(e.variant, {"participants": set(), "events": Counter(), "adherence": [0, 0]})
        if e.event_name == "budget_exposure":
            v["participants"].add(e.customer_id)
            members[(pop, e.variant)].add(e.customer_id)
        elif e.event_name == "budget_adherence":
            v["adherence"][1] += 1
            v["adherence"][0] += int((e.value or 0) >= 1)
        else:
            v["events"][e.event_name] += 1
    out = {}
    for pop, variants in pops.items():
        out[pop] = {}
        for variant, v in variants.items():
            ids = list(members[(pop, variant)])
            dets = db.execute(select(ScreenDetection.action, ScreenDetection.status, ScreenDetection.source, func.count())
                              .where(ScreenDetection.customer_id.in_(ids or ["-"]))
                              .group_by(ScreenDetection.action, ScreenDetection.status, ScreenDetection.source)).all()
            total = sum(n for *_, n in dets)
            auto = sum(n for a, st, src, n in dets if src != "user")
            rejected = sum(n for a, st, src, n in dets if st == "rejected" and src != "user")
            money_auto = sum(n for a, st, src, n in dets if a in ("bought", "payment", "subscription") and src != "user")
            money_rejected = sum(n for a, st, src, n in dets if a in ("bought", "payment", "subscription") and src != "user" and st == "rejected")
            confirmed = db.scalar(select(func.count()).select_from(ScreenTransaction).where(
                ScreenTransaction.customer_id.in_(ids or ["-"]), ScreenTransaction.kind == "purchase", ScreenTransaction.status == "confirmed")) or 0
            recording = db.scalar(select(func.count(func.distinct(ScreenDetection.customer_id))).where(ScreenDetection.customer_id.in_(ids or ["-"]))) or 0
            k, n = v["adherence"]
            out[pop][variant] = {
                "participants": len(v["participants"]), "customers_recording": recording, "screen_detections": total,
                "confirmed_screen_purchases": confirmed, "events": dict(v["events"]),
                "budget_adherence": {"months": n, "adhered": k, "rate": round(k / n, 4) if n else None, "ci95": _wilson(k, n)},
                "correction_rate": round(rejected / auto, 4) if auto else None,
                "purchase_false_positive_rate": round(money_rejected / money_auto, 4) if money_auto else None,
            }
    real = out.get("real", {})
    a, b = real.get(SHOPPING), real.get(SHOPPING_BUDGET)
    decision = (_two_prop(a["budget_adherence"]["adhered"], a["budget_adherence"]["months"], b["budget_adherence"]["adhered"],
                          b["budget_adherence"]["months"]) if a and b else
                {"decided": False, "reason": "No real customers in both variants yet."})
    return {"experiment": BUDGET_EXPERIMENT_NAME, "primary_metric": "budget_adherence", "populations": out,
            "primary_decision_real_customers": decision,
            "note": "Rates are per customer-month with an active budget. Demo and simulated customers are never mixed into real results."}
