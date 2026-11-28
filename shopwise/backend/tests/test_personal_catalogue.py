"""Purchase-driven personal catalogue and product intelligence (feature brief, parts 6.18 and 6.19).
Everything goes through the API with server-side identity (session header); purchases come from the real flows:
screen detections confirmed by the customer, the ledger's refund / cancel, and ShopWise checkout."""

import uuid
from datetime import datetime, timedelta, timezone

from app import db as dbmod
from app.engines.catalogue import Evidence, Item, build
from app.models import ScreenMlSample


def anon():
    return {"X-Session-Id": f"test-{uuid.uuid4().hex}"}


def screen(client, h, name, action="bought", price="60", **extra):
    body = {"name": name, "price": price, "currency": "INR", "site": "www.shop.example.com", "keywords": [],
            "action": action, "confirmation": "user", **extra}
    r = client.post("/screen-detections", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def catalogue(client, h):
    r = client.get("/catalogue/personal", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def groups(cat):
    return {p["category"]["slug"] for p in cat["products"]}


# ---------------------------------------------------------------- 18. catalogue
def test_no_confirmed_purchases_is_an_empty_catalogue(client):
    cat = catalogue(client, anon())
    assert cat["state"] == "empty" and cat["products"] == [] and cat["categories"] == []


def test_one_confirmed_dairy_purchase_gives_a_dairy_catalogue(client):
    h = anon()
    screen(client, h, "Toned Milk")
    cat = catalogue(client, h)
    assert cat["state"] == "ready"
    assert cat["products"][0]["name"] == "Toned Milk" and cat["products"][0]["relevance"] == "purchased"
    bought = [c for c in cat["categories"] if c["kind"] == "purchased"]
    assert [c["slug"] for c in bought] == ["dairy"]
    # Only dairy and the categories the catalogue lists as related to dairy; nothing unrelated.
    assert groups(cat) <= {"dairy", "eggs", "beverages"}
    assert not any(p["category"]["group"] in ("Electronics", "Gaming", "Fitness") for p in cat["products"])


def test_one_confirmed_bag_purchase_gives_a_laptop_bag_and_accessory_catalogue(client):
    h = anon()
    screen(client, h, 'Padded Laptop Sleeve 15"', price="999")
    cat = catalogue(client, h)
    assert cat["products"][0]["name"].startswith("Padded Laptop Sleeve")
    assert "laptop-accessories" in groups(cat)
    assert groups(cat) <= {"laptop-accessories", "laptops"}


def test_headphones_purchase_shows_headphones_and_data_backed_audio_accessories(client):
    h = anon()
    screen(client, h, "Flow Wireless Headphones", price="3999")
    cat = catalogue(client, h)
    rel = {p["category"]["slug"]: p["relevance"] for p in cat["products"]}
    assert rel["headphones"] in ("purchased", "same_category")
    assert rel.get("audio-accessories") == "related_category"
    assert groups(cat) <= {"headphones", "speakers", "audio-accessories"}


def test_multiple_confirmed_categories(client):
    h = anon()
    screen(client, h, "Toned Milk")
    screen(client, h, "Flow Wireless Headphones", price="3999")
    bought = {c["slug"] for c in catalogue(client, h)["categories"] if c["kind"] == "purchased"}
    assert bought == {"dairy", "headphones"}


def test_views_carts_checkouts_wishlists_and_pending_purchases_are_not_evidence(client):
    h = anon()
    for action in ("viewed", "added_to_cart", "checkout_started", "wishlisted"):
        screen(client, h, "Flow Wireless Headphones", action=action, price="3999")
    # A purchase seen by the desktop assistant without an order reference waits for the customer: not evidence.
    pending = screen(client, h, "Toned Milk", confirmation="auto", detection_confidence=0.9)
    assert pending["status"] == "pending_confirmation"
    assert catalogue(client, h)["state"] == "empty"


def test_confirming_a_pending_purchase_adds_it(client):
    h = anon()
    d = screen(client, h, "Toned Milk", confirmation="auto", detection_confidence=0.9)
    assert catalogue(client, h)["state"] == "empty"
    assert client.post(f"/screen-detections/{d['id']}/resolve", headers=h, json={"decision": "confirm_purchase"}).status_code == 200
    assert catalogue(client, h)["products"][0]["name"] == "Toned Milk"


def _tx(client, h, detection_id):
    return next(t for t in client.get("/screen/transactions", headers=h).json() if t["detection_id"] == detection_id)


def test_refund_and_cancel_remove_the_evidence_and_keep_other_purchases(client):
    h = anon()
    milk = screen(client, h, "Toned Milk")
    phones = screen(client, h, "Flow Wireless Headphones", price="3999")
    assert client.post(f"/screen/transactions/{_tx(client, h, milk['id'])['id']}/status", headers=h, json={"status": "refunded"}).status_code == 200
    bought = {c["slug"] for c in catalogue(client, h)["categories"] if c["kind"] == "purchased"}
    assert bought == {"headphones"}, "the refunded milk no longer counts; the headphones still do"
    client.post(f"/screen/transactions/{_tx(client, h, phones['id'])['id']}/status", headers=h, json={"status": "cancelled"})
    assert catalogue(client, h)["state"] == "empty"


def test_two_customers_have_isolated_catalogues(client):
    a, b = anon(), anon()
    screen(client, a, "Toned Milk")
    screen(client, b, "Flow Wireless Headphones", price="3999")
    assert "dairy" in groups(catalogue(client, a)) and "headphones" not in groups(catalogue(client, a))
    assert "headphones" in groups(catalogue(client, b)) and "dairy" not in groups(catalogue(client, b))


def test_shopwise_checkout_is_purchase_evidence(client):
    h = anon()
    pid = next(p["id"] for p in client.get("/products").json() if p["name"] == "Fresh Curd")
    assert client.post("/cart", headers=h, json={"product_id": pid, "quantity": 1}).status_code == 200
    assert catalogue(client, h)["state"] == "empty", "a cart item is not a purchase"
    assert client.post("/checkout", headers=h, json={"confirm": True}).status_code == 200
    assert catalogue(client, h)["products"][0]["name"] == "Fresh Curd"


def test_engine_builds_nothing_from_nothing_and_never_unrelated_items():
    items = [Item(1, "Milk", "A", "dairy", "Dairy", "Groceries", ("milk",)), Item(2, "Mouse", "B", "gaming-mice", "Gaming Mice", "Gaming")]
    assert build([], items, {}) == {"categories": [], "products": []}
    out = build([Evidence("dairy", "Milk", datetime.now(timezone.utc), "checkout", product_id=1)], items, {"dairy": []})
    assert [p["id"] for p in out["products"]] == [1]


# ---------------------------------------------------------------- 19. product intelligence
def pid_of(client, name):
    return next(p["id"] for p in client.get("/products").json() if p["name"] == name)


def detail(client, h, pid):
    return client.get(f"/catalogue/personal/products/{pid}", headers=h)


def test_product_detail_has_a_chronological_timeline_of_this_products_events(client):
    h = anon()
    screen(client, h, "Flow Wireless Headphones", action="viewed", price="3999")
    screen(client, h, "Flow Wireless Headphones", action="added_to_cart", price="3999")
    screen(client, h, "Flow Wireless Headphones", action="bought", price="3899", order_reference="FK-12345")
    r = detail(client, h, pid_of(client, "Flow Wireless Headphones"))
    assert r.status_code == 200, r.text
    d = r.json()
    assert [e["action"] for e in d["timeline"]] == ["viewed", "added_to_cart", "bought"]
    assert d["timeline"] == sorted(d["timeline"], key=lambda e: e["at"])
    assert d["summary"]["confirmed_purchases"] == 1
    assert d["summary"]["confirmed_spending"] == {"INR": "3899.00"}
    assert d["insights"]["views"] == 1 and d["insights"]["added_to_cart"] == 1
    assert d["insights"]["purchase_frequency"] is None, "no frequency from a single purchase"
    bought = d["timeline"][-1]["evidence"]
    assert bought["customer_confirmed"] is not None and bought["ai_detected"] is None
    assert bought["transaction"]["verified"] is True and bought["transaction"]["order_reference"] == "FK-12345"


def test_ai_detection_only_is_marked_as_ai_detected_not_verified(client):
    h = anon()
    screen(client, h, "Toned Milk")  # make the customer's catalogue non-empty
    screen(client, h, "Flow Wireless Headphones", action="added_to_cart", price="3999", confirmation="auto",
           detection_confidence=0.88, extraction_confidence=0.7)
    d = detail(client, h, pid_of(client, "Flow Wireless Headphones")).json()
    ev = d["timeline"][0]["evidence"]
    assert ev["ai_detected"]["detection_confidence"] == 0.88 and ev["ai_detected"]["source"] == "desktop_ocr"
    assert ev["customer_confirmed"] is None and ev["transaction"] is None
    assert d["summary"]["confirmed_purchases"] == 0 and d["summary"]["confirmed_spending"] == {}


def test_missing_price_stays_missing_and_no_screenshot_is_offered(client):
    h = anon()
    screen(client, h, "Flow Wireless Headphones", action="viewed", price=None)
    d = detail(client, h, pid_of(client, "Flow Wireless Headphones")).json()
    assert d["timeline"][0]["price_read"] is None and d["insights"]["recorded_prices"] == []
    assert d["timeline"][0]["evidence"]["screenshot_sample_id"] is None


def test_similar_product_names_stay_separate(client):
    h = anon()
    screen(client, h, "QuietWave Noise-cancelling Headphones", price="8999")
    screen(client, h, "Flow Wireless Headphones", action="viewed", price="3999")
    anc = detail(client, h, pid_of(client, "QuietWave Noise-cancelling Headphones")).json()
    flow = detail(client, h, pid_of(client, "Flow Wireless Headphones")).json()
    assert [e["action"] for e in anc["timeline"]] == ["bought"]
    assert [e["action"] for e in flow["timeline"]] == ["viewed"]


def test_refunded_purchase_shows_refunded_status(client):
    h = anon()
    d0 = screen(client, h, "Flow Wireless Headphones", price="3999")
    client.post(f"/screen/transactions/{_tx(client, h, d0['id'])['id']}/status", headers=h, json={"status": "refunded"})
    d = detail(client, h, pid_of(client, "Flow Wireless Headphones")).json()
    assert d["summary"]["status"] == "refunded" and d["summary"]["confirmed_purchases"] == 0
    assert d["timeline"][0]["evidence"]["transaction"]["status"] == "refunded"


def test_another_customer_cannot_see_my_product_activity_or_screenshots(client):
    me, other = anon(), anon()
    d0 = screen(client, me, "Flow Wireless Headphones", price="3999")
    pid = pid_of(client, "Flow Wireless Headphones")
    assert detail(client, me, pid).status_code == 200
    assert detail(client, other, pid).status_code == 404
    cid = client.get("/me", headers=me).json()["id"]
    with dbmod.session() as s:
        smp = ScreenMlSample(customer_id=cid, detection_id=d0["id"], detector="screen-activity/rules-ocr-v1",
                             predicted_action="bought", predicted_activity="bought", predicted={}, ocr_lines=[],
                             screenshot_jpeg=b"\xff\xd8\xff\xd9", screenshot_width=1, screenshot_height=1,
                             consent_level="text_and_screenshot")
        s.add(smp)
        s.commit()
        sid = smp.id
    assert detail(client, me, pid).json()["timeline"][0]["evidence"]["screenshot_sample_id"] == sid
    assert client.get(f"/catalogue/personal/screenshots/{sid}", headers=me).status_code == 200
    assert client.get(f"/catalogue/personal/screenshots/{sid}", headers=other).status_code == 404


def test_repeat_purchases_give_a_frequency_and_repeated_screens_are_not_extra_purchases(client):
    h = anon()
    screen(client, h, "Toned Milk")
    screen(client, h, "Toned Milk")  # the same screen read again: one event (duplicate window)
    d = detail(client, h, pid_of(client, "Toned Milk")).json()
    assert d["summary"]["confirmed_purchases"] == 1
    cid = client.get("/me", headers=h).json()["id"]
    from app.models import Purchase
    with dbmod.session() as s:
        s.add(Purchase(customer_id=cid, order_id="o-earlier", product_id=pid_of(client, "Toned Milk"), quantity=1,
                       unit_price=60, purchased_at=datetime.now(timezone.utc) - timedelta(days=7), source="checkout"))
        s.commit()
    d = detail(client, h, pid_of(client, "Toned Milk")).json()
    assert d["summary"]["confirmed_purchases"] == 2 and d["insights"]["purchase_frequency"]["median_days_between"] == 7.0
