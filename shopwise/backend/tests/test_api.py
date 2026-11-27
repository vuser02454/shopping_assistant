import time
import uuid

from sqlalchemy import select

from app import db as dbmod
from app.models import ActivityEvent, Purchase


def anon():
    return {"X-Session-Id": f"test-{uuid.uuid4().hex}"}


def asha():
    return {**anon(), "X-Customer-Id": "demo_asha"}


def products_by_sku(client):
    return {p["sku"]: p for p in client.get("/products").json()}


def test_identity__unknown_customer__401(client):
    assert client.get("/me", headers={**anon(), "X-Customer-Id": "nope"}).status_code == 401


def test_identity__anonymous_session__stable_customer(client):
    h = anon()
    assert client.get("/me", headers=h).json()["id"] == client.get("/me", headers=h).json()["id"]


def test_search__matches_category(client):
    names = {p["name"] for p in client.get("/products", params={"q": "gaming mice"}).json()}
    assert "Phantom Lightweight Gaming Mouse" in names


def test_demo_journey__interest_shift__recommendations_adapt(client, exp):
    exp.force = "personalized"
    h, p = anon(), products_by_sku(client)
    assert client.get("/recommendations", headers=h).json()["strategy"] == "cold_start"
    for sku in ["RUN-STRIDE", "RUN-TRAIL", "APP-TEE", "FIT-BAND", "FIT-BTL"]:
        client.post("/events", headers=h, json={"event_type": "view", "product_id": p[sku]["id"], "source": "catalog"})
        client.post("/events", headers=h, json={"event_type": "click", "product_id": p[sku]["id"], "source": "catalog"})
    recs = client.get("/recommendations", headers=h).json()
    assert recs["strategy"] == "personalized" and recs["profile"]["primary"] == ["Fitness"]
    assert {i["product"]["category"]["group"] for i in recs["items"][:4]} == {"Fitness"}

    for sku in ["GMK-MECH", "GMS-LITE", "GHS-7.1", "GMK-FULL", "GMS-MMO", "GHS-WL", "GMS-PAD"]:
        client.post("/events", headers=h, json={"event_type": "view", "product_id": p[sku]["id"], "source": "catalog"})
        client.post("/events", headers=h, json={"event_type": "click", "product_id": p[sku]["id"], "source": "catalog"})
    recs = client.get("/recommendations", headers=h).json()
    assert recs["profile"]["primary"] == ["Gaming"] and "Gaming" in recs["profile"]["emerging"]
    assert recs["items"][0]["product"]["category"]["group"] == "Gaming"
    assert "explored" in recs["items"][0]["reason"] or "Pairs" in recs["items"][0]["reason"]


def test_traditional_variant__ignores_browsing(client, exp):
    exp.force = "traditional"
    h, p = anon(), products_by_sku(client)
    before = [i["product_id"] for i in client.get("/recommendations", headers=h).json()["items"]]
    for sku in ["GMK-MECH", "GMS-LITE", "GHS-7.1"] * 3:
        client.post("/events", headers=h, json={"event_type": "click", "product_id": p[sku]["id"]})
    after = client.get("/recommendations", headers=h).json()
    assert after["strategy"] == "popular" and [i["product_id"] for i in after["items"]] == before


def test_recommendation_engagement__sent_to_flagsmith(client, exp):
    exp.force = "personalized"
    h, p = anon(), products_by_sku(client)
    pid = p["HP-ANC"]["id"]
    client.post("/events", headers=h, json={"event_type": "click", "product_id": pid, "source": "recommendation",
                                            "variant": "personalized"})
    client.post("/cart", headers=h, json={"product_id": pid, "source": "recommendation", "variant": "personalized"})
    r = client.post("/checkout", headers=h, json={"confirm": True, "variant": "personalized"})
    assert r.status_code == 200
    events = [e[0] for e in exp.tracked]
    assert events.count("product_engagement") == 2
    assert {"recommendation_click", "add_to_cart", "purchase", "order_value"} <= set(events)
    assert next(e[2] for e in exp.tracked if e[0] == "order_value") == 8999.0


def test_checkout__requires_explicit_confirmation(client):
    h, p = anon(), products_by_sku(client)
    client.post("/cart", headers=h, json={"product_id": p["MLK-1L"]["id"]})
    assert client.post("/checkout", headers=h, json={"confirm": False}).status_code == 400
    assert client.get("/cart", headers=h).json()["items"]  # nothing bought


def test_cart_without_checkout__not_a_purchase(client):
    h, p = anon(), products_by_sku(client)
    me = client.get("/me", headers=h).json()["id"]
    client.post("/cart", headers=h, json={"product_id": p["EGG-12"]["id"]})
    with dbmod.session() as s:
        assert s.scalars(select(Purchase).where(Purchase.customer_id == me)).all() == []


def test_privacy__opt_out_stops_tracking_and_experiment(client, exp):
    h, p = anon(), products_by_sku(client)
    me = client.put("/privacy", headers=h, json={"personalization_enabled": False}).json()
    assert client.post("/events", headers=h, json={"event_type": "view", "product_id": p["APP-TEE"]["id"]}).json() \
        == {"recorded": False}
    recs = client.get("/recommendations", headers=h).json()
    assert recs["strategy"] == "opted_out" and recs["enrolled"] is False
    with dbmod.session() as s:
        assert s.scalars(select(ActivityEvent).where(ActivityEvent.customer_id == me["id"])).all() == []


def test_privacy__clear_activity__keeps_orders(client):
    h, p = anon(), products_by_sku(client)
    client.post("/events", headers=h, json={"event_type": "view", "product_id": p["APP-TEE"]["id"]})
    client.post("/cart", headers=h, json={"product_id": p["APP-TEE"]["id"]})
    client.post("/checkout", headers=h, json={"confirm": True})
    deleted = client.delete("/activity", headers=h).json()["deleted"]
    assert deleted["customer_activity_events"] >= 2
    assert client.get("/experience/choices", headers=h).json()["identity"]["total_purchases"] == 1


def test_old_experience__asha__history_and_repeats(client):
    data = client.get("/experience/choices", headers=asha()).json()
    assert data["identity"]["total_purchases"] > 50
    top = data["identity"]["most_purchased"][0]
    assert top["product"]["sku"] == "MLK-1L" and top["times"] == 26
    assert data["purchase_timeline"][0]["repeat_count"] >= 1


def wait(client, h, pid):
    for _ in range(100):
        p = client.get(f"/predictions/{pid}", headers=h).json()
        if p["status"] != "running":
            return p
        time.sleep(0.05)
    raise AssertionError("prediction did not finish")


def test_prediction__asha__recurring_budget_and_grounded_insights(client):
    h = asha()
    started = client.post("/predictions", headers=h)
    assert started.status_code == 202
    p = wait(client, h, started.json()["id"])
    assert p["status"] == "completed", p["error"]
    assert [s["status"] for s in p["steps"]] == ["done"] * 6
    included = [i for i in p["items"] if i["included"]]
    skus = {i["product"]["sku"] for i in included}
    assert {"MLK-1L", "EGG-12", "RCE-5KG", "OIL-1L", "NUT-WHEY"} <= skus
    assert "RUN-STRIDE" not in {i["product"]["sku"] for i in p["items"]}  # one-time purchase
    assert float(p["total_predicted"]) == sum(float(i["estimated_cost"]) for i in included)
    assert p["insight_source"] == "template"
    assert all(i["classification"] in ("confirmed", "likely") for i in included)


def test_prediction__new_customer__empty_and_graceful(client):
    h = {**anon(), "X-Customer-Id": "demo_rohan"}
    p = wait(client, h, client.post("/predictions", headers=h).json()["id"])
    assert p["status"] == "completed" and p["total_predicted"] == "0.00" and p["items"] == []


def test_prediction__other_customer__404(client):
    pid = client.post("/predictions", headers=asha()).json()["id"]
    assert client.get(f"/predictions/{pid}", headers=anon()).status_code == 404


def test_plan__edit_and_save__budget_status(client):
    h, p = asha(), products_by_sku(client)
    body = {"month": "2026-12-01", "budget": "1000", "items": [
        {"product_id": p["MLK-1L"]["id"], "quantity": 8, "unit_price": "60", "source": "predicted"},
        {"name": "Bananas", "category_group": "Groceries", "quantity": 6, "unit_price": "10"}]}
    plan = client.put("/plans", headers=h, json=body).json()
    assert plan["total"] == "540.00" and plan["status"] == "within_budget"
    assert plan["items"][1]["price_is_estimate"] is True
    body["budget"] = "500"
    assert client.put("/plans", headers=h, json=body).json()["status"] == "over_budget"
    assert client.get("/plans/2026-12-15", headers=h).json()["total"] == "540.00"


def test_plan__manual_item_without_name__422(client):
    r = client.put("/plans", headers=asha(), json={"month": "2026-12-01", "items": [{"quantity": 1, "unit_price": "1"}]})
    assert r.status_code == 422


def test_admin__requires_token(client):
    assert client.get("/admin/overview").status_code == 403
    data = client.get("/admin/overview", headers={"X-Admin-Token": "admin-secret"}).json()
    assert data["budget"]["forecasts"] >= 1 and data["budget"]["accuracy"]["evaluated"] == 0
