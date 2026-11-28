"""Screen-recording upgrade: classification rules, confirmation, ledger, recurring payments and expenses.
Numbered tests follow the 10 scenarios in the feature brief."""

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

from app import db as dbmod
from app.engines import expenses, recurring_expenses
from app.engines.recurring_expenses import Txn
from app.engines.screen_activity import decide, merchant_from_site
from app.models import ScreenTransaction


def anon():
    return {"X-Session-Id": f"test-{uuid.uuid4().hex}"}


# What the desktop sends for a name read as the order's item on the confirmation screen itself.
ITEM = {"product_role": "PURCHASED_PRODUCT", "product_role_confidence": 0.95, "product_role_source": "this_screen"}


def post(client, h, **body):
    base = {"name": "Aurora Wireless Headphones", "price": "4999", "currency": "INR", "site": "www.shop.example.com",
            "keywords": ["add to cart"], "confirmation": "auto", "detection_confidence": 0.9}
    r = client.post("/screen-detections", headers=h, json={**base, **body})
    assert r.status_code == 201, r.text
    return r.json()


def month_total(client, h):
    e = client.get("/screen/expenses", headers=h).json()
    return D(e["currencies"]["INR"]["total_spending"])


def add_tx(client, h, *, merchant, desc, amount, day, kind="subscription", status="confirmed", currency="INR"):
    cid = client.get("/me", headers=h).json()["id"]
    with dbmod.session() as s:
        s.add(ScreenTransaction(customer_id=cid, kind=kind, merchant=merchant, description=desc, amount=D(amount),
                                currency=currency, status=status, occurred_at=datetime.combine(day, datetime.min.time(), timezone.utc)))
        s.commit()


# ---------------------------------------------------------------- rules (pure)
def test_rules__non_money_actions_never_create_money():
    for action in ("viewed", "added_to_cart", "removed_from_cart", "wishlisted", "checkout_started"):
        d = decide(action, confirmation="auto", detection_confidence=0.99, order_reference="X1", has_amount=True)
        assert d.ledger_status is None and d.status == "recorded"


def test_rules__auto_purchase_needs_order_reference_and_confidence():
    assert decide("bought", confirmation="auto", detection_confidence=0.99, order_reference=None, has_amount=True).status == "pending_confirmation"
    assert decide("bought", confirmation="auto", detection_confidence=0.6, order_reference="402-77", has_amount=True).status == "pending_confirmation"
    assert decide("bought", confirmation="auto", detection_confidence=0.9, order_reference="402-77", has_amount=True,
                  product_role="PURCHASED_PRODUCT", product_role_confidence=0.9, product_role_source="this_screen").status == "confirmed"
    assert decide("bought", confirmation="user", detection_confidence=None, order_reference=None, has_amount=True).status == "confirmed"


def test_rules__auto_purchase_needs_the_order_item_read_on_this_screen():
    """Semantic role gate: only a PURCHASED_PRODUCT read on the confirmation screen itself is auto-confirmed."""
    strong = dict(confirmation="auto", detection_confidence=0.95, order_reference="402-77", has_amount=True)
    ok = dict(product_role="PURCHASED_PRODUCT", product_role_confidence=0.9, product_role_source="this_screen")
    assert decide("bought", **strong, **ok).status == "confirmed"
    for change in ({"product_role": None}, {"product_role": "PRODUCT_RECOMMENDATION"}, {"product_role": "VIEWED_PRODUCT"},
                   {"product_role": "CART_PRODUCT"}, {"product_role": "UNKNOWN"}, {"product_role_source": "earlier_frame"},
                   {"product_role_source": None}, {"product_role_confidence": 0.6}, {"product_role_confidence": None}):
        for action in ("bought", "payment", "subscription"):
            d = decide(action, **strong, **{**ok, **change})
            assert d.status == "pending_confirmation" and d.ledger_status == "pending_confirmation", (action, change)
    # The customer's own confirmation is unaffected: they decide.
    assert decide("bought", confirmation="user", detection_confidence=None, order_reference=None, has_amount=True,
                  product_role="PRODUCT_RECOMMENDATION").status == "confirmed"


def test_rules__merchant_from_site():
    assert [merchant_from_site(s) for s in ("www.amazon.in", "amazon.co.in", "shop.example.com", "m.myntra.com")] == \
        ["Amazon", "Amazon", "Example", "Myntra"]


# ---------------------------------------------------------------- 1–5: classification through the API
def test_1_view__recorded__no_purchase(client):
    h = anon()
    r = post(client, h, action="viewed")
    assert r["status"] == "recorded" and not r["recorded_as_purchase"]
    assert client.get("/screen/transactions", headers=h).json() == []


def test_2_add_to_cart__cart_active__no_purchase(client):
    h = anon()
    post(client, h, action="added_to_cart")
    cart = client.get("/screen/cart", headers=h).json()
    assert [(c["name"], c["status"], c["merchant"]) for c in cart] == [("Aurora Wireless Headphones", "ACTIVE", "Example")]
    assert client.get("/screen/transactions", headers=h).json() == []


def test_3_checkout_without_reliable_confirmation__pending_not_counted(client):
    h = anon()
    post(client, h, action="checkout_started")
    r = post(client, h, action="bought", keywords=["thank you for your order"])
    assert r["status"] == "pending_confirmation" and r["requires_confirmation"]
    txs = client.get("/screen/transactions", headers=h).json()
    assert [t["status"] for t in txs] == ["pending_confirmation"]
    assert month_total(client, h) == 0
    assert client.get("/screen/overview", headers=h).json()["pending_confirmations"][0]["id"] == r["id"]


def test_4_confirm_purchase__ledger_confirmed__cart_updated__spending_updated(client):
    h = anon()
    post(client, h, action="added_to_cart")
    r = post(client, h, action="bought")
    out = client.post(f"/screen-detections/{r['id']}/resolve", headers=h, json={"decision": "confirm_purchase"}).json()
    assert out["status"] == "confirmed"
    assert [t["status"] for t in client.get("/screen/transactions", headers=h).json()] == ["confirmed"]
    assert [c["status"] for c in client.get("/screen/cart", headers=h).json()] == ["PURCHASED"]
    assert month_total(client, h) == D("4999")


def test_4b_order_reference_with_high_confidence__auto_confirmed(client):
    h = anon()
    r = post(client, h, action="bought", order_reference="402-1234567-1", detection_confidence=0.95, **ITEM)
    assert r["status"] == "confirmed"
    assert month_total(client, h) == D("4999")


def test_4e_recommendation_or_earlier_frame_on_order_screen__never_auto_confirmed(client):
    for i, role in enumerate(({"product_role": "PRODUCT_RECOMMENDATION", "product_role_confidence": 0.85, "product_role_source": "this_screen"},
                              {**ITEM, "product_role_source": "earlier_frame"}, {})):
        h = anon()
        r = post(client, h, action="bought", order_reference=f"FNC-{i}", detection_confidence=0.95, **role)
        assert r["status"] == "pending_confirmation" and r["requires_confirmation"], role
        assert month_total(client, h) == 0
        assert [t["status"] for t in client.get("/screen/transactions", headers=h).json()] == ["pending_confirmation"]


def test_4f_non_product_role_is_rejected(client):
    h = anon()
    for role in ("DELIVERY_PERSON", "ORDER_STATUS", "MERCHANT_NAME"):
        r = client.post("/screen-detections", headers=h, json={"name": "Whiskers the Cat", "action": "bought", "confirmation": "auto",
                                                              "product_role": role})
        assert r.status_code == 422, role
    assert client.get("/screen/transactions", headers=h).json() == []


def test_4c_not_purchased__nothing_counted(client):
    h = anon()
    r = post(client, h, action="bought")
    client.post(f"/screen-detections/{r['id']}/resolve", headers=h, json={"decision": "not_purchased"})
    assert client.get("/screen/transactions", headers=h).json() == []
    assert month_total(client, h) == 0


def test_4d_confirm_without_amount__asks_for_amount(client):
    h = anon()
    r = post(client, h, action="bought", price=None)
    res = client.post(f"/screen-detections/{r['id']}/resolve", headers=h, json={"decision": "confirm_purchase"})
    assert res.status_code == 422
    ok = client.post(f"/screen-detections/{r['id']}/resolve", headers=h, json={"decision": "confirm_purchase", "price": "1299"})
    assert ok.json()["status"] == "confirmed" and month_total(client, h) == D("1299")


def test_5_same_screen_repeatedly__one_event(client):
    h = anon()
    first = post(client, h, action="added_to_cart")
    again = post(client, h, action="added_to_cart")
    assert again["duplicate"] and again["id"] == first["id"]
    r1 = post(client, h, action="bought", order_reference="ORD-77", detection_confidence=0.95, **ITEM, name="Order summary item")
    r2 = post(client, h, action="bought", order_reference="ORD-77", detection_confidence=0.95, **ITEM, name="Order summary item")
    assert r2["duplicate"] and r1["id"] == r2["id"]
    assert len(client.get("/screen/transactions", headers=h).json()) == 1


def test_5b_removed_from_cart(client):
    h = anon()
    post(client, h, action="added_to_cart")
    post(client, h, action="removed_from_cart")
    assert [c["status"] for c in client.get("/screen/cart", headers=h).json()] == ["REMOVED"]


# ---------------------------------------------------------------- 6–8: recurring payments and expenses
def test_6_three_monthly_subscription_payments__likely_recurring_with_next_date(client):
    h = anon()
    last = date.today() - timedelta(days=10)          # paid recently, so the next payment is still ahead
    def months_back(d, n):
        y, m = divmod(d.month - 1 - n, 12)
        return date(d.year + y, m + 1, min(d.day, 28))
    last = last.replace(day=min(last.day, 28))
    days = [months_back(last, 2), months_back(last, 1), last]
    for d in days:
        add_tx(client, h, merchant="Netflix", desc="Netflix", amount="199", day=d)
    recs = client.get("/screen/recurring", headers=h).json()
    assert len(recs) == 1
    r = recs[0]
    assert (r["merchant"], r["amount"], r["billing_interval"], r["occurrence_count"], r["detection_status"]) == \
        ("Netflix", "199.00", "monthly", 3, "likely")
    assert r["estimated_next_payment"] == recurring_expenses.add_interval(days[-1], 1, 30.44).isoformat()
    assert r["evidence"]["payments"] and r["evidence"]["reason"]


def test_7_two_unrelated_purchases_same_merchant__not_recurring(client):
    h = anon()
    add_tx(client, h, merchant="Amazon", desc="Phone case", amount="499", day=date(2026, 1, 10), kind="purchase")
    add_tx(client, h, merchant="Amazon", desc="Phone case", amount="499", day=date(2026, 1, 25), kind="purchase")
    assert client.get("/screen/recurring", headers=h).json() == []


def test_8_refund__excluded_from_spending(client):
    h = anon()
    r = post(client, h, action="bought", order_reference="R-1", detection_confidence=0.95, **ITEM)
    assert month_total(client, h) == D("4999")
    tx = client.get("/screen/transactions", headers=h).json()[0]
    client.post(f"/screen/transactions/{tx['id']}/status", headers=h, json={"status": "refunded"})
    e = client.get("/screen/expenses", headers=h).json()["currencies"]["INR"]
    assert D(e["total_spending"]) == 0 and D(e["refunded_this_month"]) == D("4999")
    assert r["status"] == "confirmed"


def test_8b_currencies_are_never_added_together(client):
    h = anon()
    post(client, h, action="bought", order_reference="U-1", detection_confidence=0.95, **ITEM, price="20", currency="USD", name="Ebook one")
    post(client, h, action="bought", order_reference="I-1", detection_confidence=0.95, **ITEM, price="300", currency="INR", name="Ebook two")
    cur = client.get("/screen/expenses", headers=h).json()["currencies"]
    assert cur["USD"]["total_spending"] == "20.00" and cur["INR"]["total_spending"] == "300.00"


# ---------------------------------------------------------------- 9–10: sync and isolation
def test_9_desktop_detection_visible_to_web_overview(client):
    h = anon()
    before = client.get("/screen/overview", headers=h).json()["latest_detection_id"]
    r = post(client, h, action="bought", source="desktop_ocr")
    ov = client.get("/screen/overview", headers=h).json()
    assert ov["latest_detection_id"] == r["id"] and ov["latest_detection_id"] != before
    assert ov["pending_confirmations"][0]["source"] == "desktop_ocr"


def test_10_customer_a_cannot_touch_customer_b(client):
    a, b = anon(), anon()
    r = post(client, b, action="bought", order_reference="B-1", detection_confidence=0.95, **ITEM)
    tx = client.get("/screen/transactions", headers=b).json()[0]
    assert client.post(f"/screen-detections/{r['id']}/resolve", headers=a, json={"decision": "not_purchased"}).status_code == 404
    assert client.patch(f"/screen-detections/{r['id']}", headers=a, json={"price": "1"}).status_code == 404
    assert client.delete(f"/screen-detections/{r['id']}", headers=a).status_code == 404
    assert client.post(f"/screen/transactions/{tx['id']}/status", headers=a, json={"status": "refunded"}).status_code == 404
    assert client.get("/screen/transactions", headers=a).json() == []
    assert client.get("/screen-detections", headers=b).json()[0]["status"] == "confirmed"


# ---------------------------------------------------------------- engines directly
def test_engine__netflix_example_from_brief():
    txs = [Txn(i, "subscription", "Netflix", "Netflix", D("199"), "INR", date(2026, m, 5)) for i, m in enumerate([1, 2, 3, 4], 1)]
    r = recurring_expenses.detect(txs, date(2026, 4, 20))[0]
    assert (r["billing_interval"], r["occurrence_count"], r["estimated_next_payment"], r["detection_status"], r["confidence_label"]) == \
        ("monthly", 4, date(2026, 5, 5), "likely", "high")


def test_engine__two_payments_one_month_apart__only_possible():
    txs = [Txn(1, "subscription", "Spotify", "Spotify", D("119"), "INR", date(2026, 1, 3)),
           Txn(2, "subscription", "Spotify", "Spotify", D("119"), "INR", date(2026, 2, 3))]
    assert recurring_expenses.detect(txs, date(2026, 2, 10))[0]["detection_status"] == "possible"


def test_engine__irregular_gaps__not_recurring():
    days = [date(2026, 1, 1), date(2026, 1, 9), date(2026, 2, 20), date(2026, 3, 2)]
    txs = [Txn(i, "payment", "Swiggy", "Swiggy", D("350"), "INR", d) for i, d in enumerate(days)]
    assert recurring_expenses.detect(txs, date(2026, 3, 10)) == []


def test_engine__stopped_subscription__no_next_date_invented():
    txs = [Txn(i, "subscription", "Gym", "Gym", D("999"), "INR", date(2026, m, 1)) for i, m in enumerate([1, 2, 3], 1)]
    r = recurring_expenses.detect(txs, date(2026, 8, 1))[0]
    assert r["estimated_next_payment"] is None and r["evidence"]["may_have_stopped"]


def test_engine__expenses_exclude_pending_cancelled_and_cart():
    today = date(2026, 3, 15)
    txs = [expenses.Tx(1, "purchase", "confirmed", "A", "Electronics", D("100"), "INR", date(2026, 3, 2)),
           expenses.Tx(2, "purchase", "pending_confirmation", "A", None, D("50"), "INR", date(2026, 3, 3)),
           expenses.Tx(3, "purchase", "cancelled", "B", None, D("70"), "INR", date(2026, 3, 4)),
           expenses.Tx(4, "purchase", "confirmed", "B", "Books", D("80"), "INR", date(2026, 2, 20))]
    s = expenses.summarize(txs, today, today, cart={"INR": D("999")}, wishlist={}, recurring=[])["currencies"]["INR"]
    assert (s["total_spending"], s["confirmed_count"], s["previous_month_total"], s["change_vs_previous_pct"]) == ("100.00", 1, "80.00", 25.0)
    assert s["pending_confirmation"] == {"count": 1, "total": "50.00"} and s["cart_value"] == "999.00"
