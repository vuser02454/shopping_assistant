"""Exact and near-duplicate detection, within and across splits.

    .venv-ml/bin/python -m ml.dataset.deduplicate klarna        # perceptual hash of every Klarna screenshot
    .venv-ml/bin/python -m ml.dataset.deduplicate quick_commerce  # frames across different recordings

Near-duplicate = 64-bit pHash Hamming distance <= --bits (default 4). Results go to
<dataset>/processed/duplicates.json: groups, and which pages/frames must be dropped so that no near-identical image
appears in two splits (the later split in train < val < test order keeps nothing that matches an earlier one).
"""

from __future__ import annotations

import argparse
import json
import os
from multiprocessing import Pool
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image

from ml.dataset.fetch_sources import ROOT

_POP = np.array([bin(i).count("1") for i in range(256)], dtype=np.uint8)


def phash64(path: str) -> int:
    with Image.open(path) as im:
        return int(str(imagehash.phash(im)), 16)


def hamming_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Pairwise Hamming distances between uint64 arrays a (n) and b (m) -> (n, m) uint8."""
    x = np.bitwise_xor(a[:, None], b[None, :])
    return _POP[x.view(np.uint8).reshape(*x.shape, 8)].sum(axis=-1, dtype=np.uint8)


def near_pairs(hashes: np.ndarray, bits: int, chunk: int = 2048) -> list[tuple[int, int, int]]:
    pairs = []
    for s in range(0, len(hashes), chunk):
        d = hamming_matrix(hashes[s:s + chunk], hashes)
        ii, jj = np.nonzero(d <= bits)
        for i, j in zip(ii.tolist(), jj.tolist()):
            if s + i < j:
                pairs.append((s + i, j, int(d[i, j])))
    return pairs


def groups(n: int, pairs: list[tuple[int, int, int]]) -> list[list[int]]:
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j, _ in pairs:
        parent[find(i)] = find(j)
    out: dict[int, list[int]] = {}
    for i in range(n):
        out.setdefault(find(i), []).append(i)
    return [g for g in out.values() if len(g) > 1]


SPLIT_ORDER = {"train": 0, "val": 1, "test": 2}


def cross_split_drops(items: list[dict], grp: list[list[int]]) -> list[int]:
    """Indices to drop: in each group, every item whose split is later than the group's earliest split."""
    drop = []
    for g in grp:
        first = min(SPLIT_ORDER[items[i]["split"]] for i in g)
        drop += [i for i in g if SPLIT_ORDER[items[i]["split"]] > first]
    return sorted(drop)


def klarna(bits: int) -> dict:
    ann = ROOT / "klarna_product_page_dataset_WTL_50k" / "processed" / "annotations.jsonl"
    shots = ROOT / "klarna_product_page_dataset_screenshots_50k" / "raw"
    items = [json.loads(line) for line in ann.open()]
    items = [{"id": r["page_id"], "split": r["split"], "path": str(shots / r["screenshot"])} for r in items if r["screenshot"]]
    with Pool(max(1, (os.cpu_count() or 2) - 1)) as pool:
        hashes = np.array(pool.map(phash64, [i["path"] for i in items], chunksize=64), dtype=np.uint64)
    pairs = near_pairs(hashes, bits)
    grp = groups(len(items), pairs)
    exact = sum(1 for i, j, d in pairs if d == 0)
    cross = [g for g in grp if len({items[i]["split"] for i in g}) > 1]
    return {"dataset": "klarna_screenshots", "bits": bits, "images": len(items), "near_duplicate_pairs": len(pairs),
            "identical_hash_pairs": exact, "groups": len(grp), "cross_split_groups": len(cross),
            "drop_for_leakage": [items[i]["id"] for i in cross_split_drops(items, grp)],
            "examples": [[items[i]["id"] for i in g][:5] for g in grp[:20]],
            "hashes": {i["id"]: f"{int(h):016x}" for i, h in zip(items, hashes)}}


def quick_commerce(bits: int) -> dict:
    index = ROOT / "quick_commerce_screen_recordings" / "frames" / "index.jsonl"
    rows = [json.loads(line) for line in index.open()]
    hashes = np.array([int(r["phash"], 16) for r in rows], dtype=np.uint64)
    pairs = [(i, j, d) for i, j, d in near_pairs(hashes, bits) if rows[i]["video_id"] != rows[j]["video_id"]]
    by_video: dict[tuple[str, str], int] = {}
    for i, j, _ in pairs:
        k = tuple(sorted((rows[i]["video_id"], rows[j]["video_id"])))
        by_video[k] = by_video.get(k, 0) + 1
    return {"dataset": "quick_commerce_frames", "bits": bits, "frames": len(rows),
            "cross_recording_near_duplicate_pairs": len(pairs),
            "recording_pairs": [{"videos": list(k), "pairs": v} for k, v in sorted(by_video.items(), key=lambda kv: -kv[1])][:30],
            "note": "Recordings that share many near-identical frames must be kept in the same split (see prepare_training_data)."}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset", choices=["klarna", "quick_commerce"])
    ap.add_argument("--bits", type=int, default=4)
    a = ap.parse_args()
    res = klarna(a.bits) if a.dataset == "klarna" else quick_commerce(a.bits)
    folder = {"klarna": "klarna_product_page_dataset_WTL_50k", "quick_commerce": "quick_commerce_screen_recordings"}[a.dataset]
    out = ROOT / folder / "processed" / "duplicates.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k not in ("hashes", "drop_for_leakage", "examples", "recording_pairs")}))
    if "drop_for_leakage" in res:
        print("drop for leakage:", len(res["drop_for_leakage"]))


if __name__ == "__main__":
    main()
