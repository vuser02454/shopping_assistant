"""Admin → Label recordings: the human labelling API for the screen-activity dataset.

Every route requires the admin token. Labels are stored by ml.annotation.store (one validated JSON file per recording,
outside the database: they are training data, not customer data). Frames are addressed by recording + frame number
only, never by file path. Recordings are the public Quick Commerce dataset; no customer's screen is ever shown here.
"""


from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ml.annotation.quality import report as quality_report
from ml.annotation.store import ACTIVITIES, LabelError, LabelStore


class EventIn(BaseModel):
    id: str | None = Field(None, max_length=32)
    frame_id: int = Field(ge=1)
    activity: Literal[tuple(ACTIVITIES)]  # type: ignore[valid-type]
    product_name: str | None = Field(None, max_length=200)
    brand: str | None = Field(None, max_length=100)
    price: float | None = Field(None, ge=0)
    currency: str | None = Field(None, max_length=3)
    quantity: int | None = Field(None, ge=1, le=999)
    merchant: str | None = Field(None, max_length=100)
    notes: str | None = Field(None, max_length=500)
    verification_status: Literal["human_verified", "needs_review"] = "human_verified"
    created_at: str | None = Field(None, max_length=40)
    from_ai_draft: str | None = Field(None, max_length=40)  # the AI suggestion the person started from, if any


class DraftReviewIn(BaseModel):
    status: Literal["accepted", "rejected", "pending"]
    label_id: str | None = Field(None, max_length=32)


class ReviewedIn(BaseModel):
    reviewed: bool


def build_router(require_admin, store: LabelStore | None = None) -> APIRouter:
    store = store or LabelStore()
    r = APIRouter(prefix="/admin/labels", dependencies=[Depends(require_admin)], tags=["labelling"])

    def annotator(x_annotator: Annotated[str, Header()] = "") -> str:
        return x_annotator.strip()[:80] or "admin"

    def guard(fn):
        try:
            return fn()
        except LabelError as exc:
            msg = str(exc)
            raise HTTPException(404 if msg.startswith(("unknown", "frame out", "no such")) else 422, msg)

    @r.get("")
    def overview():
        if not store.available:
            return {"available": False, "videos": [], "activities": ACTIVITIES,
                    "message": "No frames yet. Run the dataset pipeline (docs/ML.md): fetch_sources quick_commerce, then extract_frames."}
        q = quality_report(store)
        return {"available": True, "videos": store.videos(), "activities": ACTIVITIES, "fps": store.fps(),
                "progress": store.progress(),
                "quality": {k: q[k] for k in ("training_ready", "not_ready_because", "unsure_events_counted_as_unknown",
                                              "missing_annotations", "conflicting_annotations", "invalid_annotations")}}

    @r.get("/videos/{video_id}")
    def video(video_id: str):
        return guard(lambda: {"frames": store.frames(video_id), "doc": store.load(video_id), "drafts": store.drafts(video_id)})

    @r.get("/videos/{video_id}/frames/{frame_id}")
    def frame(video_id: str, frame_id: int):
        path = guard(lambda: store.frame_path(video_id, frame_id))
        if not path.is_file():
            raise HTTPException(404, "frame missing")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @r.post("/videos/{video_id}/events")
    def save_event(video_id: str, body: EventIn, who: Annotated[str, Depends(annotator)]):
        return {"doc": guard(lambda: store.upsert_event(video_id, body.model_dump(), who))}

    @r.delete("/videos/{video_id}/events/{event_id}")
    def delete_event(video_id: str, event_id: str, who: Annotated[str, Depends(annotator)]):
        return {"doc": guard(lambda: store.delete_event(video_id, event_id, who))}

    @r.post("/videos/{video_id}/drafts/{draft_id}/review")
    def review_draft(video_id: str, draft_id: str, body: DraftReviewIn, who: Annotated[str, Depends(annotator)]):
        return {"draft": guard(lambda: store.review_draft(video_id, draft_id, body.status, who, body.label_id))}

    @r.post("/videos/{video_id}/reviewed")
    def reviewed(video_id: str, body: ReviewedIn, who: Annotated[str, Depends(annotator)]):
        return {"doc": guard(lambda: store.set_reviewed(video_id, body.reviewed, who))}

    return r
