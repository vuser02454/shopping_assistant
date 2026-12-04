"""Experiment 2: Shopping Intelligence (A) vs Shopping + Budget Intelligence (B).
Assignment, events, conditional tips, year to date, favourites / related products and analytics."""

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

from app import db as dbmod
from app import services
from app.config import Settings
from app.engines import budget_intelligence as bi
from app.models import Customer, ExperimentEvent, ScreenTransaction


def anon():
    return {"X-Session-Id": f"test-{uuid.uuid4().hex}"}


def cid(client, h):
    return client.get("/me", headers=h).json()["id"]


def screen(client, h, name="Flow Wireless Headphones", action="viewed", price="3999", **extra):
    body = {"name": name, "price": price, "currency": "INR", "site": "www.shop.example.com", "keywords": [], "action": action,
            "confirmation": "user", **extra}
    r = client.post("/screen-detections", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def variant(client, h):
    return client.get("/experiments/budget-intelligence", headers=h).json()


# ---------------------------------------------------------------- assignment
def test_assignment_is_stable_and_decided_by_the_server(client, exp):
    h = anon()
    first = variant(client, h)
    assert first["enrolled"] and first["variant"] in ("shopping", "shopping_budget")
    assert all(variant(client, h)["variant"] == first["variant"] for _ in range(5)), "no change on refresh"
    # The client can't choose: a header or query asking for the other variant changes nothing.
    other = "shopping" if first["variant"] == "shopping_budget" else "shopping_budget"
    assert client.get(f"/experiments/budget-intelligence?variant={other}", headers={**h, "X-Variant": other}).json()["variant"] == first["variant"]
    with dbmod.session() as s:
        n = s.query(ExperimentEvent).filter_by(customer_id=cid(client, h), event_name="budget_exposure").count()
    assert n == 1, "one exposure row per customer, not per page view"


def test_not_enrolled_or_opted_out_keeps_the_full_experience_and_records_nothing(client, exp):
    exp.force_budget = "not_enrolled"
    try:
        h = anon()
        v = variant(client, h)
        assert v == {"variant": "shopping_budget", "enrolled": False, "source": "flagsmith", "version": "v1"}
        assert client.post("/experiments/budget-intelligence/events", headers=h, json={"event": "favourite_click"}).json()["recorded"] is False
    finally:
        exp.force_budget = None
    h = anon()
    client.put("/privacy", headers=h, json={"personalization_enabled": False})
    assert variant(client, h)["source"] == "opted_out" and variant(client, h)["variant"] == "shopping_budget"


def test_events_are_allow_listed_and_carry_the_server_variant_and_version(client, exp):
    exp.force_budget = "shopping"
    try:
        h = anon()
        assert client.post("/experiments/budget-intelligence/events", headers=h, json={"event": "drop_table"}).status_code == 422
        assert client.post("/experiments/budget-intelligence/events", headers=h, json={"event": "budget_adherence", "value": 1}).status_code == 422
        r = client.post("/experiments/budget-intelligence/events", headers=h, json={"event": "related_click", "product_id": 1}).json()
        assert r["recorded"] and r["variant"] == "shopping"
        with dbmod.session() as s:
            e = s.query(ExperimentEvent).filter_by(customer_id=cid(client, h), event_name="related_click").one()
            assert (e.experiment, e.experiment_version, e.variant) == ("budget_intelligence_experience", "v1", "shopping")
        assert ("related_click", f"cust_{cid(client, h)}", None) in exp.tracked
    finally:
        exp.force_budget = None


def test_both_variants_use_the_identical_screen_recording_pipeline(client, exp):
    """The same screen input gives the same stored record whatever the variant."""
    out = {}
    for v in ("shopping", "shopping_budget"):
        exp.force_budget = v
        h = anon()
        r = screen(client, h, action="bought", price="3899", confirmation="auto", detection_confidence=0.9)
        out[v] = {k: r[k] for k in ("action", "status", "detected_name", "detected_price", "match_score", "recorded_as_purchase")}
    exp.force_budget = None
    assert out["shopping"] == out["shopping_budget"]
    assert out["shopping"]["status"] == "pending_confirmation", "purchase rules unchanged: no order reference, waits for the customer"


def test_the_recommendation_experiment_is_untouched(client):
    r = client.get("/recommendations?limit=4", headers=anon())
    assert r.status_code == 200 and r.json()["variant"] in ("traditional", "personalized")


# ---------------------------------------------------------------- primary metric: budget adherence
def ledger(client, h, amount, day, status="confirmed"):
    with dbmod.session() as s:
        s.add(ScreenTransaction(customer_id=cid(client, h), kind="purchase", merchant="Shop", description="Item", category="Groceries",
                                amount=D(amount), currency="INR", status=status,
                                occurred_at=datetime.combine(day, datetime.min.time(), timezone.utc)))
        s.commit()


def close(client, h, exp, month):
    with dbmod.session() as s:
        c = s.get(Customer, cid(client, h))
        return services.close_budget_month(s, c, exp, Settings(), month)


def test_budget_adherence_is_written_once_per_customer_month_and_only_with_a_budget(client, exp):
    exp.force_budget = "shopping_budget"
    try:
        last = bi.add_months(datetime.now(timezone.utc).date().replace(day=1), -1)
        h = anon()
        ledger(client, h, "900", last.replace(day=3))
        ledger(client, h, "500", last.replace(day=9), status="refunded")  # never counts
        assert close(client, h, exp, last) is None, "no budget: not in the denominator"
        client.put("/budget/settings", headers=h, json={"monthly_budget": "1000"})
        r = close(client, h, exp, last)
        assert r["adhered"] == 1.0 and r["spent"] == "900.00"
        assert close(client, h, exp, last) is None, "never twice"
        over = anon()
        ledger(client, over, "1200", last.replace(day=3))
        client.put("/budget/settings", headers=over, json={"monthly_budget": "1000"})
        assert close(client, over, exp, last)["adhered"] == 0.0
    finally:
        exp.force_budget = None


# ---------------------------------------------------------------- conditional tips (engine)
def mon(actual, projected, cats=()):
    return {"actual": str(actual), "projected_month_end": str(projected) if projected is not None else None, "categories": list(cats)}


def tips(**kw):
    base = dict(today=date(2026, 6, 15), monitor_out=mon(5000, 9000), budget=D(10000), allocations={}, full_months=4,
                forecast_confidence=0.6, upcoming=[], currency="INR")
    return bi.budget_tips(**{**base, **kw})


def kinds(t):
    return [x["condition"] for x in t]


def test_tip_1_pace_above_target_with_the_daily_limit():
    t = tips(monitor_out=mon(7000, 12000))
    assert kinds(t) == ["spending_pace_above_target"]
    f = t[0]["figures"]
    # 15 days left (30-day month); 3000 left -> 200 a day
    assert (f["above_target_by"], f["days_remaining"], f["suggested_daily_limit"]) == ("2000.00", 15, "200.00")
    assert t[0]["why"] and t[0]["action"] and t[0]["period"] == "2026-06-01 to 2026-06-15"


def test_tip_1_already_over_budget_says_so_instead_of_a_zero_daily_limit():
    t = tips(monitor_out=mon(10500, 13000))
    assert t[0]["condition"] == "spending_pace_above_target" and "already" in t[0]["action"] and "₹500" in t[0]["action"]


def test_tip_2_category_over_allocation_only_when_an_allocation_exists():
    over = {"category": "Groceries", "actual": "3500", "allocated": "3000", "remaining": "-500", "utilization_pct": 116.7, "variance": "500"}
    t = tips(monitor_out=mon(5000, 9000, [over]))
    assert "category_over_allocation" in kinds(t) and t[0]["figures"]["exceeded_by"] == "500.00"
    none = {**over, "allocated": None}
    assert "category_over_allocation" not in kinds(tips(monitor_out=mon(5000, 9000, [none])))


def test_tip_3_recurring_payment_due_this_month():
    up = [{"kind": "recurring", "name": "StreamCo Premium", "date": "2026-06-20", "amount": "499", "currency": "INR",
           "confidence": 0.82, "status": "confirmed recurring"},
          {"kind": "recurring", "name": "Gym", "date": "2026-07-02", "amount": "999", "currency": "INR", "confidence": 0.9, "status": "likely recurring"}]
    t = [x for x in tips(upcoming=up) if x["condition"] == "upcoming_recurring_payment"]
    assert len(t) == 1 and t[0]["figures"]["remaining_after_payment"] == "4501.00", "next month's payment isn't this month's"


def test_tip_4_at_risk_and_5_below_target():
    t = tips(monitor_out=mon(6000, 9500))
    assert kinds(t) == ["budget_target_at_risk"] and t[0]["figures"]["recommended_max_daily"] == "266.67"
    t = tips(monitor_out=mon(3000, 7000))
    assert kinds(t) == ["spending_below_target"]
    assert "spend" not in t[0]["action"].lower() or "savings" in t[0]["action"].lower(), "never encourages spending"
    assert tips(monitor_out=mon(5000, 8000)) == [], "no condition, no tip"


def test_tip_6_insufficient_data_is_honest_and_suppresses_forecast_tips():
    t = tips(full_months=1, monitor_out=mon(7000, 12000))
    assert kinds(t) == ["insufficient_data"]
    assert t[0]["text"] == "Not enough confirmed spending data to generate a reliable budget recommendation yet."


def test_no_budget_no_budget_tips():
    assert tips(budget=None) == []


# ---------------------------------------------------------------- year to date (engine)
def test_annual_is_actual_only_with_coverage_and_no_extrapolation():
    today = date(2026, 6, 15)
    T = lambda d, a: bi.Txn(f"k{d}{a}", d, D(a), "INR", "Groceries", "product_category")
    txns = [T(date(2025, 12, 5), "999"), T(date(2026, 2, 3), "100"), T(date(2026, 3, 3), "300"), T(date(2026, 5, 3), "200"),
            T(date(2026, 6, 2), "50")]
    a = bi.annual(txns, "INR", date(2026, 2, 3), today, {date(2026, 3, 1): D(250)})
    assert a["total"] == "650.00", "this year only, the current month as spent so far"
    months = {m["month"]: m for m in a["months"]}
    assert months["2026-01"]["total"] is None and months["2026-01"]["coverage"] == "not_tracked"
    assert months["2026-04"]["total"] == "0.00" and months["2026-06"]["coverage"] == "in_progress"
    assert months["2026-03"]["variance"] == "50.00"
    assert (a["highest_month"]["month"], a["lowest_month"]["month"]) == ("2026-03", "2026-04")
    assert a["average_full_month"] == "166.67" and a["full_months"] == 3


# ---------------------------------------------------------------- favourites and related products
def test_favourites_and_related_products_come_from_real_sources_only(client):
    h = anon()
    screen(client, h, action="added_to_cart")
    screen(client, h, action="bought", price="3899")
    screen(client, h, name="Pocket True-wireless Earbuds", action="viewed", price="2399")
    screen(client, h, name="Headphone Travel Case", action="viewed", price=None)
    favs = client.get("/shopping/favourites", headers=h).json()
    assert favs[0]["name"] == "Flow Wireless Headphones" and favs[0]["last_seen_on_screen"]["price"] == "3899.00"
    rel = client.get(f"/shopping/related/{favs[0]['id']}", headers=h).json()
    assert {"headphones", "audio-accessories", "speakers"} <= set(rel["categories"])
    assert all(p["price_kind"] == "ShopWise catalogue price" for p in rel["catalogue"])
    seen = {p["name"]: p for p in rel["seen_on_screen"]}
    assert seen["Pocket True-wireless Earbuds"]["price"] == "2399.00"
    assert seen["Headphone Travel Case"]["price"] is None, "not read, not invented"
    assert seen["Pocket True-wireless Earbuds"]["link"]["url"].startswith("https://")
    assert "Flow Wireless Headphones" not in seen, "the product itself isn't its own related product"
    assert rel["web"] == [] and "ShopWise doesn't sell" in rel["note"]
    other = anon()
    assert client.get(f"/shopping/related/{favs[0]['id']}", headers=other).json()["seen_on_screen"] == [], "only my own screen activity"
    assert client.get("/shopping/favourites", headers=other).json() == []


# ---------------------------------------------------------------- analytics
def test_analytics_separate_populations_and_never_decide_on_little_data(client, exp):
    exp.force_budget = "shopping"
    try:
        h = anon()
        variant(client, h)
        client.post("/experiments/budget-intelligence/events", headers=h, json={"event": "favourite_click"})
    finally:
        exp.force_budget = None
    r = client.get("/admin/budget-experiment", headers={"X-Admin-Token": "admin-secret"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["primary_metric"] == "budget_adherence"
    assert "real" in d["populations"] and d["populations"]["real"]["shopping"]["participants"] >= 1
    assert d["primary_decision_real_customers"]["decided"] is False
    assert client.get("/admin/budget-experiment").status_code in (401, 403, 422)


def test_tip_text_in_another_currency_is_formatted_without_recursion():
    t = tips(monitor_out=mon(7000, 12000), currency="USD")
    assert "USD 12000.00" in t[0]["why"]
