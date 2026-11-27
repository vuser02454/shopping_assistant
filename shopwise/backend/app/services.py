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
from app.engines import chat as chat_engine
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
    RecurringPattern,
    ScreenDetection,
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
        "id": d.id, "action": d.action, "detected_name": d.detected_name,
        "detected_price": str(d.detected_price) if d.detected_price is not None else None,
        "currency": d.currency, "site": d.site, "keywords": d.keywords, "match_score": d.match_score,
        "matched_product": product_dict(d.matched_product) if d.matched_product else None,
        "created_at": d.created_at.isoformat(),
    }


SCREEN_EVENT = {"viewed": "view", "added_to_cart": "add_to_cart", "bought": "purchase"}
# A purchase row needs a near-certain match: a similar product from another brand must not become a purchase
# of ours. Weaker matches still count as interest.
PURCHASE_MATCH_THRESHOLD = 0.75
SCREEN_DUPLICATE_WINDOW = timedelta(hours=6)


def record_screen_detection(db: Session, customer: Customer, session_id: str, *, name: str, price: Decimal | None,
                            currency: str | None, site: str | None, keywords: list[str],
                            action: str = "viewed") -> dict:
    """Stores a product the customer confirmed from their screen and feeds it to the interest engine.

    action: viewed | added_to_cart | bought. A confirmed purchase of a catalogue product made on another site is
    recorded in purchase_history (source 'screen') so recurring-purchase detection sees it. Unmatched products only
    record category interest."""
    if not customer.personalization_enabled:
        raise PermissionError("Personalisation is off")
    # The assistant saves automatically and an order page can stay on screen for a while: the same product, action and
    # site within the window is the same event, not a second purchase.
    duplicate = db.scalars(
        select(ScreenDetection).where(
            ScreenDetection.customer_id == customer.id, ScreenDetection.action == action,
            func.lower(ScreenDetection.detected_name) == name.lower(),
            ScreenDetection.site.is_not_distinct_from(site),
            ScreenDetection.created_at >= now() - SCREEN_DUPLICATE_WINDOW,
        ).order_by(ScreenDetection.created_at.desc()).limit(1)
    ).first()
    if duplicate is not None:
        return {**screen_detection_dict(duplicate), "category": None, "similar": [], "price_comparison": None,
                "recorded_as_purchase": duplicate.purchase_id is not None, "duplicate": True}
    products = all_products(db)
    catalog = [screen_match.CatalogEntry(p.id, p.name, p.brand, p.category_id, p.category.name, p.category.group,
                                         tuple(p.tags)) for p in products]
    result = screen_match.match(name, catalog)
    detection = ScreenDetection(customer_id=customer.id, action=action, detected_name=name, detected_price=price,
                                currency=currency,
                                site=site, keywords=keywords, matched_product_id=result.product_id,
                                category_id=result.category_id, match_score=result.score)
    db.add(detection)
    recorded_purchase = False
    if result.product_id:
        product = next(p for p in products if p.id == result.product_id)
        event = SCREEN_EVENT[action]
        if action == "bought" and result.score < PURCHASE_MATCH_THRESHOLD:
            event = "add_to_cart"  # strong intent, but not a confirmed purchase of this exact product
        elif action == "bought":
            inr = currency in (None, "INR", "₹")
            purchase = Purchase(customer_id=customer.id, order_id=f"scr-{new_id()[:8]}", product_id=product.id, quantity=1,
                                unit_price=price if (price is not None and inr) else product.price, source="screen")
            db.add(purchase)
            db.flush()
            detection.purchase_id = purchase.id
            recorded_purchase = True
        record_event(db, customer, session_id, event, product_id=product.id, source="screen",
                     attributes={"detected_name": name, "site": site})
    elif result.category_id:
        record_event(db, customer, session_id, "category_view", category_id=result.category_id, source="screen",
                     attributes={"detected_name": name, "site": site, "action": action})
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
        "duplicate": False,
    }


def delete_screen_detection(db: Session, customer: Customer, detection_id: int) -> bool:
    """Undo for an automatic save: removes the detection, the purchase line it created and the interest event it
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
    purchase_id = d.purchase_id
    db.delete(d)
    db.flush()
    if purchase_id is not None and (purchase := db.get(Purchase, purchase_id)) is not None:
        db.delete(purchase)
    db.commit()
    return True


def recent_screen_detections(db: Session, customer: Customer, limit: int = 20, action: str | None = None) -> list[dict]:
    stmt = select(ScreenDetection).where(ScreenDetection.customer_id == customer.id)
    if action:
        stmt = stmt.where(ScreenDetection.action == action)
    rows = db.scalars(stmt.order_by(ScreenDetection.created_at.desc()).limit(limit))
    return [screen_detection_dict(d) for d in rows]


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


def chat(db: Session, customer: Customer, settings: Settings, exp: Experimentation, message: str) -> dict:
    """Answers one chat message from the customer's own data. Read-only: it records no browsing events."""
    intent, query = chat_engine.classify(message)
    data: dict = {}
    if intent == "recommend":
        data = recommendations(db, customer, settings, exp, limit=4)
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
    return reply
