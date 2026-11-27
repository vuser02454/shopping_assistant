from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest

from app.engines import budget, insights, recommend
from app.engines.interest import InterestEvent, compute_profile, time_decay
from app.engines.recurring import PurchaseLine, detect

NOW = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)
W = {"purchase": 10, "add_to_cart": 8, "wishlist": 6, "search": 5, "click": 4, "view": 2,
     "remove_from_cart": -3, "skip": -0.5}
CATS = {
    "running-shoes": ("Running Shoes", "Fitness"), "fitness-accessories": ("Fitness Accessories", "Fitness"),
    "sportswear": ("Sports Apparel", "Fitness"), "gaming-keyboards": ("Gaming Keyboards", "Gaming"),
    "gaming-mice": ("Gaming Mice", "Gaming"), "gaming-headsets": ("Gaming Headsets", "Gaming"),
}


def ev(kind, slug, minutes_ago, dwell=None):
    name, group = CATS[slug]
    return InterestEvent(kind, slug, name, group, NOW - timedelta(minutes=minutes_ago), dwell)


# ------------------------------------------------------------------ interest
def test_interest__fitness_browsing__fitness_primary_and_browsing_signal():
    events = [ev("view", "running-shoes", 30), ev("click", "fitness-accessories", 28),
              ev("view", "sportswear", 25), ev("search", "running-shoes", 24)]
    profile = compute_profile(events, W, NOW)
    assert profile["primary"] == ["Fitness"]
    assert profile["groups"][0]["signal"] == "browsing"  # no cart/purchase: not purchase intent


def test_interest__shift_to_gaming__gaming_becomes_primary_and_emerging():
    fitness = [ev(k, s, 60 - i) for i, (k, s) in enumerate(
        [("view", "running-shoes"), ("click", "running-shoes"), ("view", "sportswear"), ("click", "sportswear"),
         ("view", "fitness-accessories"), ("search", "running-shoes"), ("view", "running-shoes"),
         ("click", "fitness-accessories")])]
    early = compute_profile(fitness, W, NOW)
    assert early["primary"] == ["Fitness"]
    gaming = [ev(k, s, 20 - i) for i, (k, s) in enumerate(
        [("view", "gaming-keyboards"), ("click", "gaming-keyboards"), ("view", "gaming-mice"),
         ("click", "gaming-mice"), ("search", "gaming-headsets"), ("view", "gaming-headsets"),
         ("click", "gaming-headsets"), ("view", "gaming-mice"), ("click", "gaming-keyboards")])]
    late = compute_profile(fitness + gaming, W, NOW)
    assert late["primary"] == ["Gaming"]
    assert "Fitness" in late["secondary"]
    assert "Gaming" in late["emerging"] and "Fitness" in late["declining"]


def test_interest__cart_events__marked_purchase_intent():
    profile = compute_profile([ev("view", "gaming-mice", 5), ev("add_to_cart", "gaming-mice", 4)], W, NOW)
    assert profile["groups"][0]["signal"] == "purchase_intent"


def test_time_decay__buckets():
    assert time_decay(2) == 1.0 and time_decay(48) == 0.6
    assert time_decay(24 * 21) == pytest.approx(0.3)


def test_interest__no_events__empty_profile():
    profile = compute_profile([], W, NOW)
    assert profile["primary"] == [] and profile["confidence"] == 0


# ------------------------------------------------------------------ recurring
def lines(days_ago, qty=1, price=60):
    return [PurchaseLine(NOW - timedelta(days=d), qty, Decimal(price)) for d in days_ago]


def test_recurring__single_purchase__one_time():
    p = detect(lines([3]), NOW)
    assert p.classification == "one_time" and p.next_expected_at is None


def test_recurring__two_purchases__never_confirmed():
    assert detect(lines([3, 10]), NOW).classification == "uncertain"


def test_recurring__regular_weekly__confirmed_with_next_date():
    p = detect(lines([2, 9, 16, 23, 30, 37]), NOW)
    assert p.classification == "confirmed"
    assert p.median_interval_days == 7
    assert p.next_expected_at == NOW - timedelta(days=2) + timedelta(days=7)
    assert p.confidence > 0.8


def test_recurring__irregular_intervals__uncertain():
    assert detect(lines([5, 18, 80, 150]), NOW).classification == "uncertain"


def test_recurring__lapsed_pattern__downgraded():
    p = detect(lines([100, 107, 114, 121, 128]), NOW)
    assert p.lapsed and p.classification == "likely"


def test_recurring__same_day_lines__one_occasion():
    p = detect(lines([3, 3, 10]), NOW)
    assert p.purchase_count == 2 and p.median_quantity == 1.5


# ------------------------------------------------------------------ budget
def info(price=60, pid=1, unit="1 L", tags=("milk",), rating=4.5, slug="dairy"):
    return budget.ProductInfo(pid, f"P{pid}", "Groceries", slug, unit, Decimal(price), rating, tags)


def test_budget__weekly_milk__quantity_and_cost():
    pattern = detect(lines([2, 9, 16, 23, 30], qty=2, price=58), NOW)
    month, items = budget.forecast([(info(), pattern)], [info()], NOW.date())
    assert month == date(2026, 12, 1)
    item = items[0]
    assert len(item.expected_dates) in (4, 5)
    assert item.expected_quantity == 2 * len(item.expected_dates)
    assert item.unit_price == Decimal("58.00") and item.price_source == "last_paid"
    assert item.estimated_cost == Decimal("58.00") * Decimal(str(item.expected_quantity))
    assert item.included


def test_budget__one_time_and_uncertain__excluded_from_total():
    one = detect(lines([5]), NOW)
    unsure = detect(lines([5, 18, 80, 150]), NOW)
    _, items = budget.forecast([(info(pid=1), one), (info(pid=2), unsure)], [], NOW.date())
    assert [i.product.id for i in items] == [2]  # one-time purchases are not forecast
    assert not items[0].included
    assert budget.category_totals(items) == {}


def test_budget__cheaper_same_type_alternative__savings():
    pattern = detect(lines([2, 9, 16, 23, 30]), NOW)
    alt = info(price=54, pid=2)
    _, items = budget.forecast([(info(), pattern)], [info(), alt, info(price=10, pid=3, tags=("eggs",))], NOW.date())
    assert items[0].savings["product_id"] == 2


def test_budget_status__thresholds():
    assert budget.budget_status(Decimal(80), Decimal(100)) == "within_budget"
    assert budget.budget_status(Decimal(95), Decimal(100)) == "approaching_limit"
    assert budget.budget_status(Decimal(101), Decimal(100)) == "over_budget"
    assert budget.budget_status(Decimal(101), None) == "no_budget"


# ------------------------------------------------------------------ insights
FACT = {"id": 1, "kind": "pattern", "text": "You usually buy Toned Milk every 7 days (based on 26 purchases).",
        "numbers": {"interval": 7, "count": 26}}


def test_insights__validate__rejects_invented_numbers():
    assert insights.validate("Milk shows up every 7 days for you, 26 times so far!", FACT)
    assert not insights.validate("You buy milk every 5 days and spend ₹480.", FACT)


def test_insights__no_key__templates():
    out, source = insights.generate([FACT], "", "m")
    assert source == "template" and out[0]["text"] == FACT["text"]


def test_insights__gemini_invents_number__falls_back_to_template():
    def handler(request):
        body = '[{"fact_id": 1, "text": "You buy milk every 3 days."}]'
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": body}]}}]})

    out = insights.gemini_insights([FACT], "k", "m", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert out[0]["source"] == "template" and out[0]["text"] == FACT["text"]


def test_insights__gemini_faithful__accepted():
    def handler(request):
        assert request.headers["x-goog-api-key"] == "k"
        body = '[{"fact_id": 1, "text": "Every 7 days, like clockwork: 26 milk runs so far."}]'
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": body}]}}]})

    out = insights.gemini_insights([FACT], "k", "m", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert out[0]["source"] == "gemini"


# ------------------------------------------------------------------ recommendations
def item(pid, slug, group, tags=(), pop=100, consumable=False, rating=4.4):
    return recommend.CatalogItem(pid, f"P{pid}", slug, slug.replace("-", " ").title(), group, tuple(tags), rating,
                                 500, pop, consumable)


CATALOG = [
    item(1, "running-shoes", "Fitness", ("running",), pop=900), item(2, "sportswear", "Fitness", ("running",)),
    item(3, "gaming-keyboards", "Gaming", ("gaming", "rgb")), item(4, "gaming-mice", "Gaming", ("gaming", "rgb")),
    item(5, "gaming-headsets", "Gaming", ("gaming",)), item(6, "dairy", "Groceries", ("milk",), pop=5000, consumable=True),
]
RELATED = {"gaming-keyboards": ["gaming-mice", "gaming-headsets"], "running-shoes": ["sportswear"]}


def test_recommend__cold_start__popular_fallback():
    out = recommend.personalized(CATALOG, recommend.CustomerSignals(total_weight=2), RELATED, 3)
    assert out["strategy"] == "cold_start" and out["items"][0]["product_id"] == 6


def test_recommend__gaming_interest__gaming_ranked_first_with_reason():
    signals = recommend.CustomerSignals(category_scores={"gaming-keyboards": 20}, total_weight=20, recent_products=[3])
    out = recommend.personalized(CATALOG, signals, RELATED, 3)
    ids = [i["product_id"] for i in out["items"]]
    assert set(ids) <= {3, 4, 5} and ids[0] == 3
    assert "recently explored gaming keyboards" in out["items"][0]["reason"]


def test_recommend__owned_durable_excluded_consumable_kept():
    signals = recommend.CustomerSignals(category_scores={"running-shoes": 10, "dairy": 10}, total_weight=20,
                                        purchased={1: 1, 6: 5})
    ids = [i["product_id"] for i in recommend.personalized(CATALOG, signals, RELATED, 6)["items"]]
    assert 1 not in ids and 6 in ids


def test_recommend__traditional__ignores_interest_and_spreads_groups():
    out = recommend.traditional(CATALOG, 3)
    groups = {next(c.group for c in CATALOG if c.id == i["product_id"]) for i in out["items"]}
    assert len(groups) == 3 and out["strategy"] == "popular"
