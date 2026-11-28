"""Storage for human screen-activity labels (shared by the web app's /admin/labels API and the local label_tool).

Frames come from extract_frames (frames/index.jsonl); labels are one validated JSON file per recording in
datasets/quick_commerce_screen_recordings/annotations/<video_id>.json. Standard library only, so the API's
virtualenv can import it. Labels are only ever written from a person's input; nothing here writes model output.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ml.annotation.schema import validate
from ml.dataset.fetch_sources import ROOT
from ml.dataset.normalize_labels import ACTIVITIES

VIDEO_ID = re.compile(r"^sample_\d{1,3}$")


class LabelError(ValueError):
    pass


class LabelStore:
    def __init__(self, root: Path | None = None):
        self.qc = (root or ROOT) / "quick_commerce_screen_recordings"
        self.frames_dir = self.qc / "frames"
        self.ann_dir = self.qc / "annotations"
        self._index: dict[str, list[dict]] | None = None
        self._index_mtime = 0.0
        self._lock = threading.Lock()

    # ------------------------------------------------------------ frames
    @property
    def available(self) -> bool:
        return (self.frames_dir / "index.jsonl").exists()

    def index(self) -> dict[str, list[dict]]:
        p = self.frames_dir / "index.jsonl"
        if not p.exists():
            return {}
        mtime = p.stat().st_mtime
        if self._index is None or mtime != self._index_mtime:
            out: dict[str, list[dict]] = {}
            for line in p.open():
                r = json.loads(line)
                out.setdefault(r["video_id"], []).append(r)
            self._index, self._index_mtime = out, mtime
        return self._index

    def fps(self) -> float:
        return float(json.loads((self.frames_dir / "config.json").read_text())["fps"])

    def splits(self) -> dict[str, str]:
        p = self.frames_dir / "splits.json"
        if not p.exists():
            return {}
        return {v: k for k, vs in json.loads(p.read_text())["splits"].items() for v in vs}

    def frame_path(self, video_id: str, frame_id: int) -> Path:
        if not VIDEO_ID.match(video_id) or video_id not in self.index():
            raise LabelError("unknown recording")
        if not 1 <= frame_id <= len(self.index()[video_id]):
            raise LabelError("frame out of range")
        return self.frames_dir / video_id / f"f_{frame_id:06d}.jpg"

    # ------------------------------------------------------------ labels
    def videos(self) -> list[dict]:
        sp = self.splits()
        out = []
        for v, rows in sorted(self.index().items(), key=lambda kv: int(kv[0].split("_")[1])):
            d = self.load(v)
            out.append({"video_id": v, "frames": len(rows), "duration_s": rows[-1]["timestamp"] if rows else 0,
                        "events": len(d["events"]), "reviewed": d["reviewed"], "split": sp.get(v),
                        "annotator": d.get("annotator"), "updated_at": d.get("updated_at")})
        return out

    def frames(self, video_id: str) -> list[dict]:
        self._check(video_id)
        return [{k: r[k] for k in ("frame_id", "timestamp", "transition", "redundant")} for r in self.index()[video_id]]

    def load(self, video_id: str) -> dict:
        p = self.ann_dir / f"{video_id}.json"
        if p.exists():
            return json.loads(p.read_text())
        return {"video_id": video_id, "session_id": video_id, "source_dataset": "quick_commerce", "reviewed": False,
                "annotator": None, "updated_at": None, "events": []}

    def upsert_event(self, video_id: str, raw: dict, annotator: str) -> dict:
        self._check(video_id)
        with self._lock:
            doc = self.load(video_id)
            ev = self._clean(raw)
            doc["events"] = sorted([e for e in doc["events"] if e["id"] != ev["id"]] + [ev], key=lambda e: e["frame_id"])
            return self._save(doc, annotator)

    def delete_event(self, video_id: str, event_id: str, annotator: str) -> dict:
        self._check(video_id)
        with self._lock:
            doc = self.load(video_id)
            before = len(doc["events"])
            doc["events"] = [e for e in doc["events"] if e["id"] != event_id]
            if len(doc["events"]) == before:
                raise LabelError("no such event")
            return self._save(doc, annotator)

    def set_reviewed(self, video_id: str, reviewed: bool, annotator: str) -> dict:
        self._check(video_id)
        with self._lock:
            doc = self.load(video_id)
            doc["reviewed"] = bool(reviewed)
            return self._save(doc, annotator)

    # ------------------------------------------------------------ AI drafts (suggestions, never labels)
    def drafts(self, video_id: str) -> list[dict]:
        self._check(video_id)
        p = self.qc / "annotations_ai" / f"{video_id}.json"
        return json.loads(p.read_text())["annotations"] if p.exists() else []

    def review_draft(self, video_id: str, draft_id: str, status: str, by: str, label_id: str | None = None) -> dict:
        """Record a person's decision on an AI draft. Accepting does not create a label: the person saves the label."""
        self._check(video_id)
        if status not in ("accepted", "rejected", "pending"):
            raise LabelError("status must be accepted, rejected or pending")
        p = self.qc / "annotations_ai" / f"{video_id}.json"
        if not p.exists():
            raise LabelError("no such draft")
        with self._lock:
            doc = json.loads(p.read_text())
            hit = next((a for a in doc["annotations"] if a.get("draft_id") == draft_id), None)
            if hit is None:
                raise LabelError("no such draft")
            hit["review"] = None if status == "pending" else {"status": status, "by": (by or "admin")[:80], "at": _now(), "label_id": label_id}
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False))
            tmp.replace(p)
            return hit

    def progress(self) -> dict:
        vids = self.videos()
        sp = self.splits()
        by_split: dict[str, dict] = {}
        for v in vids:
            s = by_split.setdefault(v["split"] or "unsplit", {"recordings": 0, "reviewed": 0, "events": 0})
            s["recordings"] += 1
            s["reviewed"] += v["reviewed"]
            s["events"] += v["events"]
        counts: dict[str, int] = {}
        for v in vids:
            for e in self.load(v["video_id"])["events"]:
                counts[e["activity"]] = counts.get(e["activity"], 0) + 1
        return {"by_split": by_split, "activity_counts": counts, "recordings": len(vids), "splits_defined": bool(sp)}

    # ------------------------------------------------------------ internals
    def _check(self, video_id: str) -> None:
        if not VIDEO_ID.match(video_id) or video_id not in self.index():
            raise LabelError("unknown recording")

    def _clean(self, raw: dict) -> dict:
        def num(v):
            if v in (None, ""):
                return None
            try:
                return float(str(v).replace(",", ""))
            except ValueError as exc:
                raise LabelError("price must be a number") from exc

        def text(k, n):
            return (str(raw.get(k) or "")).strip()[:n] or None

        try:
            frame_id = int(raw.get("frame_id", 0))
            q = raw.get("quantity")
            quantity = int(q) if q not in (None, "") else None
        except (TypeError, ValueError) as exc:
            raise LabelError("frame and quantity must be whole numbers") from exc
        price = num(raw.get("price"))
        status = raw.get("verification_status")
        return {"id": text("id", 32) or uuid.uuid4().hex[:12], "frame_id": frame_id, "timestamp": round((frame_id - 1) / self.fps(), 3),
                "activity": raw.get("activity"), "original_label": raw.get("activity"),
                "product_name": text("product_name", 200), "brand": text("brand", 100), "price": price,
                "currency": text("currency", 3) or ("INR" if price is not None else None), "quantity": quantity,
                "merchant": text("merchant", 100), "notes": text("notes", 500) or "", "annotation_source": "human",
                "from_ai_draft": text("from_ai_draft", 40),
                "verification_status": status if status in ("human_verified", "needs_review") else "human_verified",
                "created_at": text("created_at", 40) or _now()}

    def _save(self, doc: dict, annotator: str) -> dict:
        doc["annotator"], doc["updated_at"] = (annotator or "annotator")[:80], _now()
        errs = validate(doc, len(self.index()[doc["video_id"]]), self.fps())
        if errs:
            raise LabelError("; ".join(errs))
        self.ann_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.ann_dir / f".{doc['video_id']}.tmp"
        tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False))
        tmp.replace(self.ann_dir / f"{doc['video_id']}.json")
        return doc


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


__all__ = ["ACTIVITIES", "LabelError", "LabelStore", "VIDEO_ID"]
