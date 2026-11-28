"""Admin → Label recordings API, on a tiny synthetic frame set (no real dataset needed)."""

import json

import pytest
from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient

from app.labelling import build_router
from ml.annotation.store import LabelStore

H = {"X-Admin-Token": "admin-secret", "X-Annotator": "Tester"}


def _require(x_admin_token: str = Header("")):
    if x_admin_token != "admin-secret":
        raise HTTPException(403, "Admin token required")


@pytest.fixture()
def lab(tmp_path):
    fr = tmp_path / "quick_commerce_screen_recordings" / "frames"
    (fr / "sample_1").mkdir(parents=True)
    rows = []
    for i in range(1, 5):
        (fr / "sample_1" / f"f_{i:06d}.jpg").write_bytes(b"\xff\xd8jpeg" + bytes([i]))
        rows.append({"video_id": "sample_1", "session_id": "sample_1", "frame_id": i, "timestamp": (i - 1) / 2,
                     "path": f"frames/sample_1/f_{i:06d}.jpg", "diff": 40.0, "transition": i == 3, "redundant": False, "phash": "0"})
    (fr / "index.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    (fr / "config.json").write_text(json.dumps({"fps": 2.0}))
    (fr / "splits.json").write_text(json.dumps({"splits": {"train": [], "val": [], "test": ["sample_1"]}}))
    app = FastAPI()
    store = LabelStore(tmp_path)
    app.include_router(build_router(_require, store))
    return TestClient(app), tmp_path


def test_requires_admin_token(lab):
    c, _ = lab
    assert c.get("/admin/labels").status_code == 403
    assert c.get("/admin/labels/videos/sample_1/frames/1").status_code == 403


def test_main_app_mounts_labelling_behind_admin(client):
    assert client.get("/admin/labels").status_code == 403
    assert client.get("/admin/labels", headers={"X-Admin-Token": "admin-secret"}).status_code == 200


def test_overview_frames_and_frame_image(lab):
    c, _ = lab
    o = c.get("/admin/labels", headers=H).json()
    assert o["available"] and o["videos"][0] == {**o["videos"][0], "video_id": "sample_1", "frames": 4, "split": "test", "events": 0}
    assert "ADDED_TO_CART" in o["activities"]
    v = c.get("/admin/labels/videos/sample_1", headers=H).json()
    assert [f["frame_id"] for f in v["frames"]] == [1, 2, 3, 4] and v["frames"][2]["transition"]
    img = c.get("/admin/labels/videos/sample_1/frames/2", headers=H)
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg" and img.content.endswith(b"\x02")
    assert c.get("/admin/labels/videos/sample_1/frames/9", headers=H).status_code == 404
    assert c.get("/admin/labels/videos/sample_99/frames/1", headers=H).status_code == 404
    assert c.get("/admin/labels/videos/..%2F..%2Fetc/frames/1", headers=H).status_code == 404


def test_save_edit_delete_event_and_review(lab):
    c, root = lab
    r = c.post("/admin/labels/videos/sample_1/events", headers=H,
               json={"frame_id": 3, "activity": "ADDED_TO_CART", "product_name": "Toned Milk", "price": 27, "quantity": 2})
    ev = r.json()["doc"]["events"][0]
    assert r.status_code == 200 and ev["timestamp"] == 1.0 and ev["currency"] == "INR" and ev["annotation_source"] == "human"
    saved = json.loads((root / "quick_commerce_screen_recordings" / "annotations" / "sample_1.json").read_text())
    assert saved["annotator"] == "Tester" and saved["events"][0]["product_name"] == "Toned Milk"
    # edit in place (same id), then delete
    r = c.post("/admin/labels/videos/sample_1/events", headers=H, json={"id": ev["id"], "frame_id": 3, "activity": "REMOVED_FROM_CART"})
    assert [e["activity"] for e in r.json()["doc"]["events"]] == ["REMOVED_FROM_CART"]
    assert c.post("/admin/labels/videos/sample_1/reviewed", headers=H, json={"reviewed": True}).json()["doc"]["reviewed"]
    assert c.get("/admin/labels", headers=H).json()["progress"]["by_split"]["test"]["reviewed"] == 1
    assert c.delete(f"/admin/labels/videos/sample_1/events/{ev['id']}", headers=H).json()["doc"]["events"] == []
    assert c.delete(f"/admin/labels/videos/sample_1/events/{ev['id']}", headers=H).status_code == 404


def test_rejects_invalid_labels(lab):
    c, _ = lab
    bad = [{"frame_id": 3, "activity": "MAYBE_BOUGHT"}, {"frame_id": 0, "activity": "WISHLISTED"},
           {"frame_id": 3, "activity": "WISHLISTED", "price": -5}, {"frame_id": 3, "activity": "WISHLISTED", "quantity": 0}]
    for body in bad:
        assert c.post("/admin/labels/videos/sample_1/events", headers=H, json=body).status_code == 422, body
    assert c.post("/admin/labels/videos/sample_1/events", headers=H, json={"frame_id": 99, "activity": "WISHLISTED"}).status_code == 422


def test_no_frames_yet(tmp_path):
    app = FastAPI()
    app.include_router(build_router(_require, LabelStore(tmp_path)))
    o = TestClient(app).get("/admin/labels", headers=H).json()
    assert o["available"] is False and "extract_frames" in o["message"]


def test_ai_drafts_are_suggestions_and_reviews_are_recorded(lab):
    c, root = lab
    d = root / "quick_commerce_screen_recordings" / "annotations_ai"
    d.mkdir(parents=True)
    d.joinpath("sample_1.json").write_text(json.dumps({"annotations": [
        {"draft_id": "sample_1-d001", "frame_number": 3, "activity": "ADDED_TO_CART", "annotation_source": "AI_GENERATED",
         "requires_human_review": True, "review": None}]}))
    v = c.get("/admin/labels/videos/sample_1", headers=H).json()
    assert v["drafts"][0]["draft_id"] == "sample_1-d001" and v["doc"]["events"] == []      # a draft is not a label
    assert c.get("/admin/labels", headers=H).json()["progress"]["by_split"]["test"]["events"] == 0
    saved = c.post("/admin/labels/videos/sample_1/events", headers=H,
                   json={"frame_id": 3, "activity": "ADDED_TO_CART", "from_ai_draft": "sample_1-d001"}).json()["doc"]["events"][0]
    assert saved["annotation_source"] == "human" and saved["from_ai_draft"] == "sample_1-d001"
    r = c.post("/admin/labels/videos/sample_1/drafts/sample_1-d001/review", headers=H, json={"status": "accepted", "label_id": saved["id"]})
    assert r.json()["draft"]["review"]["status"] == "accepted" and r.json()["draft"]["review"]["by"] == "Tester"
    assert c.post("/admin/labels/videos/sample_1/drafts/nope/review", headers=H, json={"status": "rejected"}).status_code == 404
    assert c.post("/admin/labels/videos/sample_1/drafts/sample_1-d001/review", headers=H, json={"status": "maybe"}).status_code == 422
