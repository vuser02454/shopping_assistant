"""Extract frames from the Quick Commerce recordings, detect screen transitions and drop redundant frames.

    .venv-ml/bin/python -m ml.dataset.extract_frames [--fps 2] [--height 864] [--video sample_1]

Per video: datasets/quick_commerce_screen_recordings/frames/<video_id>/f_000001.jpg … plus one index row per
frame in frames/index.jsonl:

    {"video_id", "session_id", "frame_id", "timestamp", "path", "diff", "transition", "redundant", "phash"}

* timestamp: seconds from the start of the recording ((frame_id - 1) / fps, ffmpeg's fps filter);
* diff: mean absolute grey-level change against the previous frame (0-255, on 64x128 thumbnails);
* transition: diff >= --transition (a new screen or a fast scroll; calibrated on sample_1: ~p70 of diffs);
* redundant: near-identical to the last kept frame (perceptual-hash distance <= --dup-bits);
* exact duplicate videos (same sha256 in the manifest) are extracted once; the copy is recorded as a duplicate.
Audio is never extracted. Each video is one recording session (the dataset has no session metadata).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image

from ml.dataset.fetch_sources import ROOT

QC = ROOT / "quick_commerce_screen_recordings"
FRAMES = QC / "frames"


def frame_diff(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())


def thumb(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("L").resize((64, 128)))


def annotate(paths: list[Path], fps: float, transition: float, dup_bits: int, video_id: str) -> list[dict]:
    rows, prev, last_kept_hash = [], None, None
    for i, p in enumerate(paths, 1):
        t = thumb(p)
        h = imagehash.phash(Image.open(p))
        diff = frame_diff(t, prev) if prev is not None else 255.0
        redundant = bool(last_kept_hash is not None and (h - last_kept_hash) <= dup_bits and diff < transition)
        if not redundant:
            last_kept_hash = h
        rows.append({"video_id": video_id, "session_id": video_id, "frame_id": i, "timestamp": round((i - 1) / fps, 3),
                     "path": str(p.relative_to(QC)), "diff": round(diff, 2), "transition": bool(diff >= transition),
                     "redundant": redundant, "phash": str(h)})
        prev = t
    return rows


def duplicate_videos() -> dict[str, str]:
    """{duplicate_video_id: original_video_id} from the manifest's sha256."""
    seen, dups = {}, {}
    for f in sorted(json.loads((QC / "manifest.json").read_text())["files"], key=lambda f: int(f["file"][7:-4]) if f["file"].startswith("sample_") else 0):
        if f["file"].endswith(".mp4"):
            vid = f["file"][:-4]
            if f["sha256"] in seen:
                dups[vid] = seen[f["sha256"]]
            else:
                seen[f["sha256"]] = vid
    return dups


def extract(video_id: str, fps: float, height: int) -> list[Path]:
    out = FRAMES / video_id
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(QC / "raw" / f"{video_id}.mp4"), "-an",
                    "-vf", f"fps={fps},scale=-2:{height}", "-q:v", "3", str(out / "f_%06d.jpg")], check=True)
    return sorted(out.glob("f_*.jpg"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--height", type=int, default=864)
    ap.add_argument("--transition", type=float, default=30.0)
    ap.add_argument("--dup-bits", type=int, default=4)
    ap.add_argument("--video")
    a = ap.parse_args()
    dups = duplicate_videos()
    videos = sorted((p.stem for p in (QC / "raw").glob("*.mp4")), key=lambda v: int(v.split("_")[1]))
    if a.video:
        videos = [a.video]
    index = FRAMES / "index.jsonl"
    keep = [json.loads(line) for line in index.open()] if index.exists() else []
    keep = [r for r in keep if r["video_id"] not in videos]
    for v in videos:
        if v in dups:
            print(f"{v}: exact duplicate of {dups[v]}, not extracted")
            continue
        rows = annotate(extract(v, a.fps, a.height), a.fps, a.transition, a.dup_bits, v)
        keep += rows
        print(f"{v}: {len(rows)} frames, {sum(r['transition'] for r in rows)} transitions, "
              f"{sum(not r['redundant'] for r in rows)} kept", flush=True)
    FRAMES.mkdir(parents=True, exist_ok=True)
    with index.open("w") as f:
        for r in sorted(keep, key=lambda r: (int(r["video_id"].split("_")[1]), r["frame_id"])):
            f.write(json.dumps(r) + "\n")
    (FRAMES / "config.json").write_text(json.dumps({**vars(a), "duplicates": dups}, indent=2))


if __name__ == "__main__":
    main()
