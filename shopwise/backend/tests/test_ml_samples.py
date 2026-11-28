"""Opt-in training samples from screen recording: consent, refusals, redaction, labels from the customer's answers."""

import base64
import uuid

import pytest

from app.engines import ml_samples as eng


def anon():
    return {"X-Session-Id": f"test-{uuid.uuid4().hex}"}


def jpeg(w=640, h=400) -> bytes:
    """Smallest JPEG-shaped bytes the header parser accepts (SOI, APP0, SOF0 with the size, EOI)."""
    return (b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
            + b"\xff\xc0\x00\x11\x08" + h.to_bytes(2, "big") + w.to_bytes(2, "big") + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01"
            + b"\xff\xd9")


LINES = [{"text": "Added to cart", "top": 10, "left": 5, "width": 100, "height": 20, "confidence": 91},
         {"text": "Aurora Wireless Headphones", "top": 40, "left": 5, "width": 200, "height": 24, "confidence": 88},
         {"text": "Deliver to asha@example.com, call 98765 43210", "top": 80, "left": 5, "width": 300, "height": 18, "confidence": 80}]


# ---------------------------------------------------------------- engine
def test_redaction_and_sensitive():
    assert eng.redact("mail asha@example.com or +91 98765 43210, ref 12345678") == "mail [email] or [number], ref [number]"
    assert eng.redact("₹4,999 for 2 items") == "₹4,999 for 2 items"           # prices and quantities stay
    assert eng.is_sensitive("Enter your OTP") and eng.is_sensitive("4111 1111 1111 1111") and not eng.is_sensitive("Added to cart")


def test_check_sample_rules():
    with pytest.raises(eng.SampleRefused, match="not agreed"):
        eng.check_sample(consent="off", action="added_to_cart", lines=LINES, screenshot=None)
    with pytest.raises(eng.SampleRefused, match="not views"):
        eng.check_sample(consent="text", action="viewed", lines=LINES, screenshot=None)
    with pytest.raises(eng.SampleRefused, match="Sensitive"):
        eng.check_sample(consent="text", action="bought", lines=LINES + [{"text": "CVV"}], screenshot=None)
    with pytest.raises(eng.SampleRefused, match="consent level"):
        eng.check_sample(consent="text", action="bought", lines=LINES, screenshot=jpeg())
    with pytest.raises(eng.SampleRefused, match="JPEG"):
        eng.check_sample(consent="text_and_screenshot", action="bought", lines=LINES, screenshot=b"\x89PNG....")
    with pytest.raises(eng.SampleRefused, match="JPEG"):
        eng.check_sample(consent="text_and_screenshot", action="bought", lines=LINES, screenshot=jpeg(4000, 3000))
    out = eng.check_sample(consent="text_and_screenshot", action="bought", lines=LINES, screenshot=jpeg())
    assert out[2]["text"] == "Deliver to [email], call [number]" and set(out[0]) == {"text", "top", "left", "width", "height", "confidence"}
    assert eng.jpeg_size(jpeg(640, 400)) == (640, 400)


def test_labels_from_customer_answers():
    assert eng.label_from_resolution("bought", "confirm_purchase", "bought") == {
        "label_status": "verified", "verified_activity": "PURCHASE_CONFIRMED", "is_correct": True, "verification_source": "user_confirmed"}
    corrected = eng.label_from_resolution("bought", "added_to_cart", "added_to_cart")
    assert corrected["verified_activity"] == "ADDED_TO_CART" and corrected["is_correct"] is False and corrected["verification_source"] == "user_corrected"
    assert eng.label_from_resolution("payment", "not_purchased", "payment")["label_status"] == "rejected"
    assert eng.label_from_resolution("bought", "ignore", "bought")["label_status"] == "unverified"


# ---------------------------------------------------------------- API
def _detect(client, h, action="added_to_cart", **kw):
    body = {"name": "Aurora Wireless Headphones", "price": "4999", "site": "www.amazon.in", "action": action, "confirmation": "auto", **kw}
    r = client.post("/screen-detections", headers=h, json=body)
    assert r.status_code in (200, 201), r.text
    return r.json()


def test_api_consent_flow_and_refusals(client):
    h = anon()
    d = _detect(client, h)
    assert client.get("/screen/ml-consent", headers=h).json()["level"] == "off"
    assert client.post("/screen/ml-samples", headers=h, json={"detection_id": d["id"], "lines": LINES}).status_code == 403
    assert client.put("/screen/ml-consent", headers=h, json={"level": "text"}).json()["level"] == "text"
    shot = base64.b64encode(jpeg()).decode()
    assert client.post("/screen/ml-samples", headers=h, json={"detection_id": d["id"], "lines": LINES, "screenshot_jpeg_b64": shot}).status_code == 403
    r = client.post("/screen/ml-samples", headers=h, json={"detection_id": d["id"], "lines": LINES})
    assert r.status_code == 201 and r.json()["predicted_activity"] == "ADDED_TO_CART" and r.json()["label_status"] == "unverified"
    assert client.post("/screen/ml-samples", headers=h, json={"detection_id": d["id"], "lines": LINES}).json()["duplicate"] is True
    # someone else cannot attach a sample to this detection; "viewed" is never a sample
    other = anon()
    client.put("/screen/ml-consent", headers=other, json={"level": "text"})
    assert client.post("/screen/ml-samples", headers=other, json={"detection_id": d["id"], "lines": LINES}).status_code == 404
    v = _detect(client, h, action="viewed", name="Something Viewed")
    assert client.post("/screen/ml-samples", headers=h, json={"detection_id": v["id"], "lines": LINES}).status_code == 403
    assert client.post("/screen/ml-samples", headers=h, json={"detection_id": d["id"], "lines": LINES, "screenshot_jpeg_b64": "@@@"}).status_code == 422


def test_api_stores_redacted_text_and_screenshot_then_consent_changes(client, database):
    from sqlalchemy import select

    from app import db as dbmod
    from app.models import ScreenMlSample

    h = anon()
    client.put("/screen/ml-consent", headers=h, json={"level": "text_and_screenshot"})
    d = _detect(client, h, action="wishlisted", name="Desk Lamp")
    s = client.post("/screen/ml-samples", headers=h, json={"detection_id": d["id"], "lines": LINES,
                                                           "screenshot_jpeg_b64": base64.b64encode(jpeg(800, 500)).decode()}).json()
    assert s["has_screenshot"] and s["consent_level"] == "text_and_screenshot"
    with dbmod.session() as db:
        row = db.scalar(select(ScreenMlSample).where(ScreenMlSample.id == s["id"]))
        assert (row.screenshot_width, row.screenshot_height) == (800, 500)
        assert "asha@example.com" not in str(row.ocr_lines) and "[email]" in str(row.ocr_lines)
    # down to text: screenshots removed, samples kept
    client.put("/screen/ml-consent", headers=h, json={"level": "text"})
    listed = client.get("/screen/ml-samples", headers=h).json()
    assert listed["total"] == 1 and listed["samples"][0]["has_screenshot"] is False
    # off: everything deleted
    assert client.put("/screen/ml-consent", headers=h, json={"level": "off"}).json()["deleted_samples"] == 1
    assert client.get("/screen/ml-samples", headers=h).json()["total"] == 0


def test_api_customer_answer_becomes_the_label(client):
    h = anon()
    client.put("/screen/ml-consent", headers=h, json={"level": "text"})
    d = _detect(client, h, action="bought", name="Smart Watch", price="12999")
    assert d["requires_confirmation"]                                  # no order reference: needs the customer's OK
    s = client.post("/screen/ml-samples", headers=h, json={"detection_id": d["id"], "lines": LINES}).json()
    assert s["predicted_activity"] == "PURCHASE_CONFIRMED" and s["label_status"] == "unverified"
    client.post(f"/screen-detections/{d['id']}/resolve", headers=h, json={"decision": "added_to_cart"})
    got = client.get("/screen/ml-samples", headers=h).json()["samples"][0]
    assert got["label_status"] == "verified" and got["verified_activity"] == "ADDED_TO_CART"
    assert got["is_correct"] is False and got["verification_source"] == "user_corrected"


def test_api_answer_before_sample_and_cascade_delete(client):
    h = anon()
    client.put("/screen/ml-consent", headers=h, json={"level": "text"})
    d = _detect(client, h, action="payment", name="Electricity Bill", price="1450")
    client.post(f"/screen-detections/{d['id']}/resolve", headers=h, json={"decision": "not_purchased"})
    s = client.post("/screen/ml-samples", headers=h, json={"detection_id": d["id"], "lines": LINES}).json()
    assert s["label_status"] == "rejected" and s["is_correct"] is False
    client.delete(f"/screen-detections/{d['id']}", headers=h)          # undo / delete the detection
    assert client.get("/screen/ml-samples", headers=h).json()["total"] == 0


def test_api_delete_samples_and_admin_stats(client):
    h = anon()
    client.put("/screen/ml-consent", headers=h, json={"level": "text"})
    ids = [client.post("/screen/ml-samples", headers=h, json={"detection_id": _detect(client, h, name=f"Item {k}")["id"], "lines": LINES}).json()["id"]
           for k in range(2)]
    assert client.delete(f"/screen/ml-samples/{ids[0]}", headers=h).json()["deleted"] == 1
    assert client.delete(f"/screen/ml-samples/{ids[0]}", headers=h).status_code == 404
    assert client.get("/admin/ml-samples/stats").status_code == 403
    stats = client.get("/admin/ml-samples/stats", headers={"X-Admin-Token": "admin-secret"}).json()
    assert stats["by_predicted_activity"]["ADDED_TO_CART"]["total"] >= 1 and "lines" not in str(stats)
    assert client.delete("/screen/ml-samples", headers=h).json()["deleted"] == 1


def test_redaction_removes_upi_ids():
    assert eng.redact("UPI ID: misrajput9993@okicici · pay 98765@ybl") == "UPI ID: [upi id] · pay [upi id]"
