"""OCR the non-redundant frames of the Quick Commerce recordings (input for AI-drafted annotations).

    .venv-ml/bin/python -m ml.annotation.ocr_frames sample_9 sample_12 sample_13 [--workers 6] [--all]

Frames are upscaled 2x (text in these recordings is ~8 px high; measured: 2x reads item counts, prices and titles that
native size misses), OCR'd with the desktop app's Tesseract.js model (desktop/scripts/ocr-frames.cjs), and boxes are
mapped back to the frame's own pixels. Output: datasets/quick_commerce_screen_recordings/ocr/<video>.jsonl (git-ignored).
Temporary upscaled images are deleted afterwards.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from ml.annotation.store import LabelStore

DESKTOP = Path(__file__).resolve().parents[3] / "desktop"
SCALE = 2


def ocr_video(store: LabelStore, video: str, workers: int) -> Path:
    rows = [r for r in store.index()[video] if not r["redundant"] or r["transition"]]
    out = store.qc / "ocr" / f"{video}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f"ocr_{video}_"))
    try:
        with (tmp / "list.tsv").open("w") as f:
            for r in rows:
                im = Image.open(store.qc / r["path"])
                p = tmp / f"{r['frame_id']:06d}.png"
                im.resize((im.width * SCALE, im.height * SCALE), Image.LANCZOS).save(p)
                f.write(f"{r['frame_id']}\t{p}\n")
        raw = tmp / "out.jsonl"
        subprocess.run(["node", "scripts/ocr-frames.cjs", str(tmp / "list.tsv"), str(raw), str(workers)], cwd=DESKTOP, check=True)
        recs = sorted((json.loads(line) for line in raw.open()), key=lambda r: r["frame_id"])
        with out.open("w") as f:
            for r in recs:
                for line in r["lines"]:
                    line["bbox"] = [round(v / SCALE, 1) for v in line["bbox"]]
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("videos", nargs="*")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--missing", action="store_true", help="only recordings without OCR output yet")
    a = ap.parse_args()
    store = LabelStore()
    every = sorted(store.index(), key=lambda v: int(v.split("_")[1]))
    vids = (every if a.all else [v for v in every if not (store.qc / "ocr" / f"{v}.jsonl").exists()] if a.missing
            else a.videos)
    for v in vids:
        print(f"{v}: {ocr_video(store, v, a.workers)}", flush=True)


if __name__ == "__main__":
    main()
