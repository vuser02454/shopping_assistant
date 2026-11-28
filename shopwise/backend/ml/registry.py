"""Model registry: versions, provenance, metrics and deployment status for every ML model.

Stored in ml/models/registry.json (small, committed; artifacts themselves are git-ignored).

Statuses: CANDIDATE -> EVALUATED -> STAGING -> PRODUCTION -> ARCHIVED.
Rules:
* EVALUATED needs an evaluation report on held-out test data;
* PRODUCTION needs an approver, and is refused for models trained on non-commercial data
  (Klarna CC BY-NC-SA, Synerise CC BY-NC) because ShopWise may be used commercially;
* only one PRODUCTION model per task; promoting archives nothing — the previous one becomes STAGING so it can be
  restored with rollback();
* the existing rules + OCR detector is registered as the permanent fallback and cannot be archived.
Nothing is ever promoted automatically.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

REGISTRY = Path(__file__).resolve().parent / "models" / "registry.json"
STATUSES = ["CANDIDATE", "EVALUATED", "STAGING", "PRODUCTION", "ARCHIVED"]
NON_COMMERCIAL_SOURCES = {"klarna_product_page_dataset_WTL_50k", "klarna_product_page_dataset_screenshots_50k",
                          "synerise_recsys2025"}
BASELINE = {
    "id": "screen-activity/rules-ocr-v1", "task": "screen-activity", "name": "rules-ocr", "version": "v1",
    "kind": "rules", "description": "Existing ShopWise detector: Tesseract OCR + rules (desktop/src/detect.cjs) "
                                    "+ app/engines/screen_activity.py decisions.",
    "data_sources": [], "commercial_use": True, "status": "PRODUCTION", "fallback": True,
    "artifact": "desktop/src/detect.cjs", "metrics": None, "history": []}


class RegistryError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Registry:
    def __init__(self, path: Path = REGISTRY):
        self.path = path
        self.models: dict[str, dict] = {}
        if path.exists():
            self.models = {m["id"]: m for m in json.loads(path.read_text())["models"]}
        if BASELINE["id"] not in self.models:
            self.models[BASELINE["id"]] = {**BASELINE, "registered_at": _now()}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"models": sorted(self.models.values(), key=lambda m: m["id"])}, indent=2))
        tmp.replace(self.path)

    def get(self, model_id: str) -> dict:
        if model_id not in self.models:
            raise RegistryError(f"unknown model {model_id}")
        return self.models[model_id]

    def register(self, *, task: str, name: str, version: str, kind: str, data_sources: list[str], artifact: str,
                 classes: list[str], config: str | None = None, description: str = "") -> dict:
        mid = f"{task}/{name}-{version}"
        if mid in self.models:
            raise RegistryError(f"{mid} already registered; bump the version")
        commercial = not (set(data_sources) & NON_COMMERCIAL_SOURCES)
        m = {"id": mid, "task": task, "name": name, "version": version, "kind": kind, "description": description,
             "data_sources": data_sources, "commercial_use": commercial,
             "licence_note": None if commercial else "trained on non-commercial data: experiment-only",
             "classes": classes, "artifact": artifact, "config": config, "metrics": None,
             "status": "CANDIDATE", "fallback": False, "registered_at": _now(), "trained_at": _now(), "history": []}
        self.models[mid] = m
        return m

    def _move(self, m: dict, status: str, by: str | None, note: str) -> None:
        m["history"].append({"at": _now(), "from": m["status"], "to": status, "by": by, "note": note})
        m["status"] = status

    def record_evaluation(self, model_id: str, report_path: str, summary: dict) -> dict:
        m = self.get(model_id)
        if m["status"] not in ("CANDIDATE", "EVALUATED"):
            raise RegistryError(f"cannot re-evaluate a model in {m['status']}")
        m["metrics"] = {"report": report_path, **summary}
        self._move(m, "EVALUATED", None, "evaluation report recorded")
        return m

    def to_staging(self, model_id: str, by: str) -> dict:
        m = self.get(model_id)
        if m["status"] != "EVALUATED":
            raise RegistryError("only EVALUATED models can be staged")
        self._move(m, "STAGING", by, "staged for experiments")
        return m

    def production(self, task: str) -> dict | None:
        return next((m for m in self.models.values() if m["task"] == task and m["status"] == "PRODUCTION"), None)

    def promote(self, model_id: str, *, approved_by: str, reason: str) -> dict:
        m = self.get(model_id)
        if not approved_by:
            raise RegistryError("promotion needs an approver")
        if m["status"] != "STAGING":
            raise RegistryError("only STAGING models can be promoted")
        if not m["commercial_use"]:
            raise RegistryError(f"{model_id} was trained on non-commercial data and cannot go to production")
        current = self.production(m["task"])
        if current:
            self._move(current, "STAGING", approved_by, f"replaced by {model_id}")
        self._move(m, "PRODUCTION", approved_by, reason)
        return m

    def rollback(self, task: str, *, by: str, reason: str) -> dict:
        """Put back the model that was in production before the current one (default: the rules baseline)."""
        current = self.production(task)
        if current is None:
            raise RegistryError("nothing in production")
        previous = None
        # the model demoted when `current` was promoted carries a note "replaced by <current id>"
        for m in self.models.values():
            if any(h["note"] == f"replaced by {current['id']}" for h in m["history"]) and m["status"] == "STAGING":
                previous = m
        previous = previous or self.get(BASELINE["id"])
        if previous is current:
            raise RegistryError("already on the fallback")
        self._move(current, "STAGING", by, f"rolled back: {reason}")
        self._move(previous, "PRODUCTION", by, f"restored by rollback: {reason}")
        return previous

    def archive(self, model_id: str, by: str, reason: str) -> dict:
        m = self.get(model_id)
        if m["fallback"]:
            raise RegistryError("the fallback detector cannot be archived")
        if m["status"] == "PRODUCTION":
            raise RegistryError("roll back before archiving a production model")
        self._move(m, "ARCHIVED", by, reason)
        return m
