"""Budget intelligence: financial integrity, calculations, forecasting and security (feature brief section 18).
Integration tests go through the API with server-side identity; engine tests check the formulas directly."""

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

from app import db as dbmod
from app.engines import budget_intelligence as bi
from app.models import Purchase, ScreenTransaction


def anon():
    return {"X-Session-Id": f"test-{uuid.uuid4().hex}"}


def cid(client, h):
    return client.get("/me", headers=h).json()["id"]


def intel(client, h):
    r = client.get("/budget/intelligence", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def screen(client, h, name="Toned Milk", action="bought", price="60", **extra):
    body = {"name": name, "price": price, "currency": "INR", "site": "www.shop.example.com", "keywords": [], "action": action,
            "confirmation": "user", **extra}
    r = client.post("/screen-detections", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def ledger(client, h, amount, day, *, kind="purchase", status="confirmed", currency="INR", merchant="Shop", desc="Item",
           category="Groceries"):
    with dbmod.session() as s:
        s.add(ScreenTransaction(customer_id=cid(client, h), kind=kind, merchant=merchant, description=desc, category=category,
                                amount=D(amount), currency=currency, status=status,
                                occurred_at=datetime.combine(day, datetime.min.time(), timezone.utc)))
        s.commit()


def actual_now(client, h):
    return D(intel(client, h)["actual"]["this_month"])


TODAY = datetime.now(timezone.utc).date()
FIRST = TODAY.replace(day=1)


# ---------------------------------------------------------------- financial integrity
def test_1_to_4_views_carts_wishlists_and_unconfirmed_purchases_are_not_spending(client):
    h = anon()
    screen(client, h, action="viewed")
    screen(client, h, action="added_to_cart")
    screen(client, h, action="wishlisted")
    pending = screen(client, h, confirmation="auto", detection_confidence=0.9)
    assert pending["status"] == "pending_confirmation"
    pid = next(p["id"] for p in client.get("/products").json() if p["name"] == "Fresh Curd")
    client.post("/cart", headers=h, json={"product_id": pid, "quantity": 2})
    assert actual_now(client, h) == 0


def test_5_confirmed_purchase_is_spending_and_counted_once(client):
    h = anon()
    screen(client, h, price="60")  # matched catalogue product: a purchase_history line AND a ledger row
    d = intel(client, h)
    assert D(d["actual"]["this_month"]) == D("60.00")
    assert len([t for t in d["transactions"] if t["name"]]) == 1, "not counted twice"


def test_6_7_refunded_and_cancelled_are_not_spending(client):
    h = anon()
    a = screen(client, h, price="60")
    b = screen(client, h, name="Fresh Curd", price="45")
    txs = {t["detection_id"]: t["id"] for t in client.get("/screen/transactions", headers=h).json()}
    client.post(f"/screen/transactions/{txs[a['id']]}/status", headers=h, json={"status": "refunded"})
    assert actual_now(client, h) == D("45.00")
    client.post(f"/screen/transactions/{txs[b['id']]}/status", headers=h, json={"status": "cancelled"})
    assert actual_now(client, h) == 0


def test_8_recurring_payments_are_not_double_counted_in_the_forecast(client):
    h = anon()
    for i in range(1, 5):
        day = bi.add_months(FIRST, -i).replace(day=5)
        ledger(client, h, "499", day, kind="subscription", merchant="StreamCo", desc="StreamCo Premium", category=None)
    d = intel(client, h)
    # 3 complete months of exactly 499 -> forecast 499, not 499 + the 499 commitment.
    assert D(d["predicted"]["next_month"]) == D("499.00")
    assert d["predicted"]["by_category"] == {"Subscriptions": "499.00"}


def test_9_currencies_are_never_combined(client):
    h = anon()
    ledger(client, h, "100", TODAY)
    ledger(client, h, "50", TODAY, currency="USD")
    d = intel(client, h)
    assert d["currency"] == "INR" and D(d["actual"]["this_month"]) == D("100.00") and d["other_currencies"] == ["USD"]


def test_10_predictions_and_accepted_estimates_never_become_actual(client):
    h = anon()
    ledger(client, h, "100", TODAY)
    before = intel(client, h)
    r = client.post("/budget/estimates", headers=h, json={"key": "replenish:1:2026-12", "decision": "accepted", "amount": "999"})
    assert r.status_code == 200
    client.post("/budget/scenario", headers=h, json={"category_change_pct": {"Groceries": 50}})
    after = intel(client, h)
    assert after["actual"] == before["actual"]


# ---------------------------------------------------------------- calculations (engine)
def T(day, amount, cat="Groceries", key=None, **kw):
    return bi.Txn(key or f"k{day}{amount}{cat}", day, D(amount), "INR", cat, "product_category", **kw)


def test_history_windows_category_shares_and_missing_months():
    today = date(2026, 6, 15)
    txns = [T(date(2026, 2, 10), "100"), T(date(2026, 3, 10), "200"), T(date(2026, 3, 11), "100", "Electronics"),
            T(date(2026, 5, 10), "300")]  # April tracked but no spending -> a real zero
    h = bi.history(txns, "INR", date(2026, 2, 1), today)
    cov = {m["month"]: m["coverage"] for m in h["series"]}
    assert cov["2026-01"] == "not_tracked" and cov["2026-02"] == "full" and cov["2026-06"] == "in_progress"
    assert [m["total"] for m in h["series"] if m["month"] in ("2026-01", "2026-04")] == [None, "0.00"]
    w3 = h["windows"]["3"]
    assert w3["total"] == "600.00" and w3["average"] == "200.00" and w3["median"] == "300.00"
    assert h["windows"]["6"]["available"] is False
    shares = {c["category"]: c["share_pct"] for c in h["categories"]}
    assert shares == {"Groceries": 85.7, "Electronics": 14.3}  # 600/700 and 100/700 of complete-month spending


def test_partial_first_month_is_not_a_full_month():
    h = bi.history([T(date(2026, 5, 20), "50")], "INR", date(2026, 5, 20), date(2026, 7, 2))
    cov = {m["month"]: m["coverage"] for m in h["series"]}
    assert cov["2026-05"] == "partial" and cov["2026-06"] == "full"


def test_forecast_models_and_weights():
    y = [100.0, 200.0, 300.0]
    assert bi.f_mean3(y) == 200.0
    assert bi.f_wma(y) == 0.5 * 300 + 0.3 * 200 + 0.2 * 100  # w1 (most recent) + w2 + w3 = 1
    assert bi.f_ses([100.0, 200.0]) == 150.0


def test_backtest_picks_the_lowest_error_and_reports_metrics():
    fc = bi.forecast_total([D(x) for x in (100, 100, 100, 100, 100, 100)])
    assert fc["value"] == D("100.00") and fc["method"] == "mean_3"  # all exact: simplest model wins the tie
    m = fc["backtest"]["mean_3"]
    assert m["points"] == 3 and m["mae"] == 0 and m["rmse"] == 0 and m["mape_pct"] == 0
    assert 0 < fc["confidence"] <= 0.95


def test_insufficient_history_is_flagged_with_low_confidence():
    assert bi.forecast_total([])["value"] is None
    one = bi.forecast_total([D(500)])
    assert one["value"] == D("500.00") and one["confidence"] <= 0.1 and "Too little history" in one["reason"]


def test_one_off_large_purchases_stay_actual_but_leave_the_forecast_base():
    txns = [T(date(2026, m, 5), "100", key=f"a{m}") for m in (1, 2, 3)] + [T(date(2026, 2, 9), "5000", "Electronics", key="laptop")]
    assert bi.one_off_keys(txns) == {"laptop"}


def test_monitor_remaining_utilization_variance_and_alerts():
    m = bi.monitor(month=date(2026, 6, 1), today=date(2026, 6, 15), actual_by_cat={"Groceries": D(7500)}, budget=D(10000),
                   allocations={"Groceries": D(8000)}, forecast_month=D(9000), thresholds=[70, 90, 100], upcoming=[], average_month=None)
    t = m["total"]
    assert (t["remaining"], t["utilization_pct"], t["variance"]) == ("2500.00", 75.0, "-2500.00")
    g = m["categories"][0]
    assert (g["utilization_pct"], g["remaining"], g["variance"]) == (93.8, "500.00", "-500.00")
    keys = {a["key"] for a in m["alerts"]}
    assert "2026-06:cat:Groceries:90" in keys and "2026-06:total:70" in keys
    # 7500 + 9000 x 15/30 remaining = 12000 > 10000
    assert m["projected_month_end"] == "12000.00" and "2026-06:projection" in keys


def test_allocation_reconciles_with_the_budget_and_flags_shortfalls():
    needs = {"Groceries": D(5000), "Entertainment": D(3000), "Electronics": D(2000)}
    ok = bi.suggest_allocation(D(20000), D(4000), needs)
    total = sum(D(a["suggested"]) for a in ok["allocations"]) + D(ok["savings"]) + D(ok["unallocated"])
    assert total == D(20000) and not ok["insufficient"]
    tight = bi.suggest_allocation(D(9000), D(1000), needs)  # 8000 spendable for 10000 of needs
    got = {a["category"]: D(a["suggested"]) for a in tight["allocations"]}
    assert got["Groceries"] == D(5000), "essentials kept whole"
    assert got["Entertainment"] + got["Electronics"] == D(3000) and D(tight["shortfall"]) == D(2000)
    assert sum(got.values()) + D(tight["savings"]) + D(tight["unallocated"]) == D(9000)
    worse = bi.suggest_allocation(D(3000), D(0), needs)
    assert worse["insufficient"] and sum(D(a["suggested"]) for a in worse["allocations"]) == D(3000)
    assert bi.suggest_allocation(D(1000), D(2000), needs)["insufficient"]


def test_scenario_is_deterministic_and_saves_nothing():
    needs = {"Food & Dining": D(2000), "Groceries": D(5000), "Subscriptions": D(1000)}
    r = bi.simulate(needs, D(10000), D(1000), bi.Scenario(category_change_pct={"Food & Dining": -15}, price_change_pct={"Groceries": 5},
                                                          cancel_recurring=[{"name": "StreamCo", "monthly": "499"}]))
    cats = {c["category"]: c["scenario"] for c in r["categories"]}
    assert cats == {"Food & Dining": "1700.00", "Groceries": "5250.00", "Subscriptions": "501.00"}
    assert r["expected_change"] == "-549.00" and r["fits_budget"] is True and r["headroom"] == "1549.00"


def test_price_intelligence_same_product_only():
    rows = [T(date(2026, 1, 1), "100", key="p1", product_id=7, unit_price=D(100), name="Milk"),
            T(date(2026, 2, 1), "100", key="p2", product_id=7, unit_price=D(100), name="Milk"),
            T(date(2026, 3, 1), "115", key="p3", product_id=7, unit_price=D(115), name="Milk"),
            T(date(2026, 3, 1), "90", key="p4", product_id=8, unit_price=D(90), name="Milk (Value)")]
    out = {r["product_id"]: r for r in bi.price_intelligence(rows)}
    assert out[7]["change_pct"] == 15.0 and out[7]["previous_price"] == "100.00" and out[7]["significant"] is True
    assert out[8]["change_pct"] is None, "never compared with a different product"


def test_classification_basis_and_uncertainty():
    assert bi.classify(slug="dairy", group="Groceries", kind="purchase") == ("Groceries", "product_category")
    assert bi.classify(slug=None, group="Fitness", kind="purchase") == ("Other", "unknown")  # spans clothing / wellness
    assert bi.classify(slug=None, group=None, kind="subscription") == ("Subscriptions", "transaction_kind")
    assert bi.classify(slug="dairy", group=None, kind="purchase", override="Household") == ("Household", "override")


# ---------------------------------------------------------------- planning API
def test_settings_allocations_and_overrides_are_kept(client):
    h = anon()
    ledger(client, h, "100", TODAY, category=None)
    r = client.put("/budget/settings", headers=h, json={"monthly_budget": "10000", "savings_target": "2000",
                                                         "allocations": {"Groceries": "5000"}, "alert_thresholds": [80, 100]})
    assert r.status_code == 200
    d = r.json()
    assert d["planned"]["monthly_budget"] == "10000.00" and d["planned"]["allocations"] == {"Groceries": "5000.00"}
    key = d["transactions"][0]["key"]
    assert d["transactions"][0]["category"] == "Other" and d["transactions"][0]["uncertain"]
    d = client.put("/budget/categories", headers=h, json={"key": key, "category": "Household"}).json()
    assert d["transactions"][0]["category"] == "Household" and d["actual"]["by_category"] == {"Household": "100.00"}
    assert intel(client, h)["transactions"][0]["category"] == "Household", "kept across recalculation"
    assert client.put("/budget/settings", headers=h, json={"allocations": {"Yachts": "1"}}).status_code == 422


def test_acknowledged_alerts_are_not_repeated(client):
    h = anon()
    ledger(client, h, "950", TODAY)
    d = client.put("/budget/settings", headers=h, json={"monthly_budget": "1000"}).json()
    keys = [a["key"] for a in d["monitor"]["alerts"]]
    assert any(k.endswith("total:90") for k in keys)
    client.post("/budget/alerts/ack", headers=h, json={"keys": keys})
    assert intel(client, h)["monitor"]["alerts"] == []


def test_scenario_endpoint_saves_only_on_request(client):
    h = anon()
    assert client.post("/budget/scenario", headers=h, json={"monthly_budget": "15000"}).status_code == 200
    assert intel(client, h)["saved_scenarios"] == []
    client.post("/budget/scenario", headers=h, json={"monthly_budget": "15000", "save_as": "Tighter month"})
    assert [s["name"] for s in intel(client, h)["saved_scenarios"]] == ["Tighter month"]


# ---------------------------------------------------------------- security
def test_customers_cannot_read_or_change_each_others_budget(client):
    me, other = anon(), anon()
    ledger(client, me, "100", TODAY)
    client.put("/budget/settings", headers=me, json={"monthly_budget": "5000"})
    key = intel(client, me)["transactions"][0]["key"]
    theirs = intel(client, other)
    assert theirs["actual"]["this_month"] == "0.00" and theirs["planned"]["monthly_budget"] is None and theirs["transactions"] == []
    assert client.put("/budget/categories", headers=other, json={"key": key, "category": "Household"}).status_code == 404
    assert intel(client, me)["transactions"][0]["category"] == "Groceries"


def test_unauthenticated_and_forged_requests_are_rejected(client):
    assert client.get("/budget/intelligence").status_code == 422  # no session
    assert client.get("/budget/intelligence", headers={**anon(), "X-Customer-Id": "nope"}).status_code == 401
    # The API has no way to write a transaction: predictions / scenarios can't be inserted as actual spending.
    assert client.post("/budget/settings", headers=anon(), json={"actual": "1"}).status_code == 405


def test_checkout_history_and_purchase_lines_dedup(client):
    h = anon()
    pid = next(p["id"] for p in client.get("/products").json() if p["name"] == "Fresh Curd")
    with dbmod.session() as s:
        s.add(Purchase(customer_id=cid(client, h), order_id="o-1", product_id=pid, quantity=2, unit_price=D("45"),
                       purchased_at=datetime.now(timezone.utc), source="checkout"))
        s.commit()
    assert actual_now(client, h) == D("90.00")
