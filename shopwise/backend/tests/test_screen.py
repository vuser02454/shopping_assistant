from app.engines.screen_match import CatalogEntry, match, tokens
from tests.test_api import anon

CATALOG = [
    CatalogEntry(1, "Phantom Lightweight Gaming Mouse", "Nexus Gaming", 10, "Gaming Mice", "Gaming", ("gaming", "wireless", "esports")),
    CatalogEntry(2, "Strike TKL Mechanical Keyboard", "Nexus Gaming", 11, "Gaming Keyboards", "Gaming", ("gaming", "mechanical", "rgb")),
    CatalogEntry(3, "Toned Milk", "FreshFarm", 12, "Dairy", "Groceries", ("milk", "daily", "fresh")),
]


def test_tokens__drops_stopwords_numbers_and_plurals():
    assert tokens("Buy Now: 2 Gaming Mice for Rs 999") == {"gaming", "mice"}
    assert tokens("Running Shoes") == {"running", "shoe"}


def test_match__close_name__matches_product():
    r = match("Nexus Phantom Lightweight Wireless Gaming Mouse (Black)", CATALOG)
    assert r.product_id == 1 and r.category_id == 10 and r.score >= 0.5


def test_match__unknown_product__falls_back_to_category():
    r = match("Logitech G502 gaming mouse", CATALOG)
    assert r.product_id in (None, 1)
    assert r.category_id == 10


def test_match__nothing_related__no_match():
    r = match("Ceramic flower vase", CATALOG)
    assert r.product_id is None and r.category_id is None


def test_screen_detection__matched__stored_and_feeds_interest(client):
    h = anon()
    r = client.post("/screen-detections", headers=h, json={
        "name": "Phantom Lightweight Gaming Mouse", "price": "2299", "currency": "INR", "site": "example-store.in",
        "keywords": ["add to cart", "price"]})
    assert r.status_code == 201
    body = r.json()
    assert body["matched_product"]["sku"] == "GMS-LITE"
    assert body["price_comparison"] == {"shopwise_price": "2499.00", "detected_price": "2299.00", "difference": "-200.00"}
    assert all(p["category"]["slug"] == "gaming-mice" for p in body["similar"])
    interests = client.get("/interests", headers=h).json()
    assert interests["groups"][0]["group"] == "Gaming"
    assert client.get("/screen-detections", headers=h).json()[0]["detected_name"] == "Phantom Lightweight Gaming Mouse"


def test_screen_detection__opted_out__409_and_nothing_stored(client):
    h = anon()
    client.put("/privacy", headers=h, json={"personalization_enabled": False})
    assert client.post("/screen-detections", headers=h, json={"name": "Toned Milk"}).status_code == 409
    assert client.get("/screen-detections", headers=h).json() == []


def test_screen_detection__cleared_with_activity(client):
    h = anon()
    client.post("/screen-detections", headers=h, json={"name": "Toned Milk 1 L"})
    assert client.delete("/activity", headers=h).json()["deleted"]["screen_detections"] == 1
    assert client.get("/screen-detections", headers=h).json() == []


def test_screen_detection__validation(client):
    assert client.post("/screen-detections", headers=anon(), json={"name": "x"}).status_code == 422
    assert client.post("/screen-detections", headers=anon(), json={"name": "Milk", "price": "-1"}).status_code == 422


def test_screen_detection__added_to_cart__intent_event(client):
    h = anon()
    r = client.post("/screen-detections", headers=h, json={"name": "Strike TKL Mechanical Keyboard", "action": "added_to_cart"})
    assert r.status_code == 201 and r.json()["action"] == "added_to_cart"
    g = client.get("/interests", headers=h).json()["groups"][0]
    assert g["group"] == "Gaming" and g["signal"] == "purchase_intent"
    assert [d["action"] for d in client.get("/screen-detections?action=added_to_cart", headers=h).json()] == ["added_to_cart"]
    assert client.get("/screen-detections?action=bought", headers=h).json() == []


def test_screen_detection__bought_catalogue_product__recorded_as_screen_purchase(client):
    from sqlalchemy import select

    from app import db as dbmod
    from app.models import Purchase

    h = anon()
    me = client.get("/me", headers=h).json()["id"]
    r = client.post("/screen-detections", headers=h, json={"name": "Toned Milk 1 L", "price": "58", "action": "bought"})
    assert r.json()["matched_product"]["sku"] == "MLK-1L" and r.json()["recorded_as_purchase"] is True
    with dbmod.session() as s:
        rows = s.scalars(select(Purchase).where(Purchase.customer_id == me)).all()
    assert [(p.source, str(p.unit_price), p.quantity) for p in rows] == [("screen", "58.00", 1)]


def test_screen_detection__bought_unknown_product__no_purchase_row(client):
    h = anon()
    client.post("/screen-detections", headers=h, json={"name": "Logitech G502 gaming mouse", "action": "bought"})
    assert client.get("/experience/choices", headers=h).json()["identity"]["total_purchases"] == 0


def test_screen_detection__invalid_action__422(client):
    assert client.post("/screen-detections", headers=anon(), json={"name": "Milk", "action": "stolen"}).status_code == 422


def test_screen_detection__same_product_again__not_saved_twice(client):
    h = anon()
    body = {"name": "Phantom Lightweight Gaming Mouse", "price": "2299", "site": "shop.example", "action": "bought"}
    first = client.post("/screen-detections", headers=h, json=body).json()
    assert first["duplicate"] is False and first["recorded_as_purchase"] is True
    again = client.post("/screen-detections", headers=h, json={**body, "name": "phantom lightweight gaming mouse"}).json()
    assert again["duplicate"] is True and again["id"] == first["id"]
    assert len(client.get("/screen-detections", headers=h).json()) == 1
    # A different action on the same product is a new event (added to cart, then bought).
    cart = client.post("/screen-detections", headers=h, json={**body, "action": "added_to_cart"}).json()
    assert cart["duplicate"] is False


def test_screen_detection__undo__removes_detection_purchase_and_interest(client):
    h = anon()
    saved = client.post("/screen-detections", headers=h, json={
        "name": "Phantom Lightweight Gaming Mouse", "price": "2299", "action": "bought"}).json()
    assert saved["recorded_as_purchase"] is True
    assert client.delete(f"/screen-detections/{saved['id']}", headers=h).json() == {"deleted": saved["id"]}
    assert client.get("/screen-detections", headers=h).json() == []
    assert client.get("/interests", headers=h).json()["groups"] == []
    assert client.delete("/activity", headers=h).json()["deleted"].get("screen_detections", 0) == 0
    assert client.delete(f"/screen-detections/{saved['id']}", headers=h).status_code == 404


def test_screen_detection__undo__other_customer_cannot(client):
    saved = client.post("/screen-detections", headers=anon(), json={"name": "Toned Milk 1 L"}).json()
    assert client.delete(f"/screen-detections/{saved['id']}", headers=anon()).status_code == 404
