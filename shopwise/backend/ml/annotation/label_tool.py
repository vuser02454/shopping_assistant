"""Standalone local labelling page (same storage as the web app's Admin → Label recordings).

    cd shopwise/backend && .venv-ml/bin/python -m ml.annotation.label_tool --annotator "your name"
    open http://127.0.0.1:8765

The main way to label is inside the ShopWise web app at /admin/labels. This script is for labelling without the app
running. Binds to 127.0.0.1 only; frames are served only by (recording, frame number), never by path.
"""

from __future__ import annotations

import argparse
import json
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ml.annotation.store import ACTIVITIES, LabelError, LabelStore

PAGE = Path(__file__).with_name("label_tool.html")
STORE = LabelStore()


class Handler(BaseHTTPRequestHandler):
    annotator = "annotator"

    def log_message(self, *args) -> None:  # quiet
        pass

    def _send(self, body: bytes, ctype: str, status=HTTPStatus.OK, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status=HTTPStatus.OK) -> None:
        self._send(json.dumps(obj).encode(), "application/json", status)

    def do_GET(self) -> None:
        path = self.path.split("?")[0]
        try:
            if path == "/":
                return self._send(PAGE.read_bytes(), "text/html; charset=utf-8", extra={
                    "Content-Security-Policy": "default-src 'self'; img-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'"})
            if path == "/api/videos":
                return self._json({"videos": STORE.videos(), "activities": ACTIVITIES, "annotator": self.annotator, "fps": STORE.fps()})
            if m := re.fullmatch(r"/api/videos/(sample_\d+)", path):
                return self._json({"frames": STORE.frames(m.group(1)), "doc": STORE.load(m.group(1))})
            if m := re.fullmatch(r"/frames/(sample_\d+)/f_(\d{6})\.jpg", path):
                f = STORE.frame_path(m.group(1), int(m.group(2)))
                return self._send(f.read_bytes(), "image/jpeg", extra={"Cache-Control": "max-age=86400"})
        except LabelError as exc:
            return self._json({"error": str(exc)}, HTTPStatus.NOT_FOUND)
        self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        m = re.fullmatch(r"/api/videos/(sample_\d+)/(events|events/delete|reviewed)", self.path)
        if not m:
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        if self.headers.get("Origin") not in (None, f"http://{self.headers.get('Host')}"):
            return self._json({"error": "cross-origin request refused"}, HTTPStatus.FORBIDDEN)
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 100_000)) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._json({"error": "bad json"}, HTTPStatus.BAD_REQUEST)
        v, action = m.group(1), m.group(2)
        try:
            if action == "events":
                doc = STORE.upsert_event(v, body, self.annotator)
            elif action == "events/delete":
                doc = STORE.delete_event(v, str(body.get("id")), self.annotator)
            else:
                doc = STORE.set_reviewed(v, bool(body.get("reviewed")), self.annotator)
        except LabelError as exc:
            return self._json({"errors": [str(exc)]}, HTTPStatus.BAD_REQUEST)
        self._json({"doc": doc})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--annotator", default="annotator")
    a = ap.parse_args()
    if not STORE.available:
        raise SystemExit("No frames yet: run `python -m ml.dataset.extract_frames` first.")
    Handler.annotator = a.annotator[:80]
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"Labelling tool: http://127.0.0.1:{a.port}  (Ctrl+C to stop)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
