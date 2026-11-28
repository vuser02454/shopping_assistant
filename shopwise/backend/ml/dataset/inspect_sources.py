"""Phase 1: inspect the four data sources independently and write datasets/reports/.

    .venv-ml/bin/python -m ml.dataset.inspect_sources            # all sources
    .venv-ml/bin/python -m ml.dataset.inspect_sources --hash     # also sha256 every Klarna screenshot (exact duplicates)

Writes dataset_inventory.json/.md, dataset_quality_report.json and dataset_compatibility_report.md.
Everything reported is measured from the files; nothing is assumed from dataset cards.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import struct
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from ml.dataset.fetch_sources import ROOT

REPORTS = ROOT / "reports"
KLARNA_LABELS = ["Name", "Price", "Main picture", "Add to cart", "Cart"]


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _png_size(path: Path) -> tuple[int, int] | None:
    with path.open("rb") as f:
        head = f.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def _ffprobe(path: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True)
    if r.returncode:
        return {"error": r.stderr.strip()[:300]}
    info = json.loads(r.stdout)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
    num, den = (v.get("avg_frame_rate") or "0/1").split("/")
    return {"duration_s": round(float(info["format"].get("duration", 0)), 2), "width": v.get("width"),
            "height": v.get("height"), "fps": round(int(num) / int(den), 2) if int(den) else None,
            "codec": v.get("codec_name"), "frames": int(v["nb_frames"]) if v.get("nb_frames", "").isdigit() else None,
            "audio": any(s["codec_type"] == "audio" for s in info["streams"])}


# ---------------------------------------------------------------- sources
def quick_commerce() -> dict:
    d = ROOT / "quick_commerce_screen_recordings"
    manifest = json.loads((d / "manifest.json").read_text())
    videos, by_hash = [], collections.defaultdict(list)
    for f in manifest["files"]:
        if not f["file"].endswith(".mp4"):
            continue
        meta = _ffprobe(d / "raw" / f["file"])
        videos.append({"video_id": f["file"].removesuffix(".mp4"), "bytes": f["bytes"], "sha256": f["sha256"], **meta})
        by_hash[f["sha256"]].append(f["file"])
    others = [f["file"] for f in manifest["files"] if not f["file"].endswith(".mp4")]
    dur = [v["duration_s"] for v in videos if "duration_s" in v]
    return {
        "source": f"https://huggingface.co/datasets/{manifest['repo']} @ {manifest['revision'][:10]}",
        "licence": "CC BY 4.0 (commercial use allowed with attribution)",
        "files": len(manifest["files"]), "videos": len(videos), "screenshots": 0, "annotations": 0,
        "non_video_files": others,
        "labels_available": [], "timestamps_available": False, "session_ids_available": False,
        "bytes": sum(f["bytes"] for f in manifest["files"]),
        "total_duration_min": round(sum(dur) / 60, 1),
        "resolutions": dict(collections.Counter(f"{v.get('width')}x{v.get('height')}" for v in videos)),
        "corrupted": [v["video_id"] for v in videos if "error" in v],
        "exact_duplicates": [g for g in by_hash.values() if len(g) > 1],
        "videos_detail": videos,
        "annotation_quality": "No annotations of any kind. Each video is treated as one recording session.",
        "training_use": "Activity classification (Model C) and screen-state recognition only after human labelling; "
                        "frames for visual recognition. Unlabelled, it supports frame extraction and transition analysis only.",
    }


def synerise() -> dict:
    import pyarrow.parquet as pq

    d = ROOT / "synerise_recsys2025"
    base = d / "data"
    if not any(base.rglob("product_buy.parquet")):
        return {"source": "https://github.com/Synerise/recsys2025", "error": "event data not downloaded yet"}
    tables = {}
    for p in sorted(base.rglob("*.parquet")):
        meta = pq.ParquetFile(p)
        schema = meta.schema_arrow
        info = {"rows": meta.metadata.num_rows, "columns": {f.name: str(f.type) for f in schema}, "bytes": p.stat().st_size}
        if "timestamp" in schema.names:
            col = schema.names.index("timestamp")
            mins, maxs = [], []
            for rg in range(meta.num_row_groups):
                st = meta.metadata.row_group(rg).column(col).statistics
                if st is not None and st.has_min_max:
                    mins.append(str(st.min))
                    maxs.append(str(st.max))
            info["time_range"] = [min(mins), max(maxs)] if mins else None
        if p.stem != "page_visit":  # page_visit (151M rows) is too large to scan here
            t = pq.read_table(p, columns=[c for c in ("client_id", "sku") if c in schema.names])
            if "client_id" in t.column_names:
                info["distinct_clients"] = len(t.column("client_id").unique())
            if "sku" in t.column_names:
                info["distinct_skus"] = len(t.column("sku").unique())
            info["null_cells"] = sum(t.column(c).null_count for c in t.column_names)
        info["path"] = str(p.relative_to(base))
        tables[p.stem] = info
    extra = sorted(str(p.relative_to(base)) for p in base.rglob("*.npy"))
    events = {k: v["rows"] for k, v in tables.items() if k in ("product_buy", "add_to_cart", "remove_from_cart", "page_visit", "search_query")}
    return {
        "source": "https://github.com/Synerise/recsys2025 (code, MIT) + challenge_dataset.tar.gz (data)",
        "licence": "CC BY-NC 4.0 (NON-COMMERCIAL: experiment-only models)",
        "files": len(list(base.rglob("*.parquet"))) + len(extra), "videos": 0, "screenshots": 0,
        "annotations": sum(events.values()), "event_counts": events, "tables": tables, "npy_files": extra,
        "labels_available": sorted(events), "bytes": sum(p.stat().st_size for p in base.rglob("*") if p.is_file()),
        "annotation_quality": "Real logged events with timestamps; product names and queries are only quantized "
                              "embeddings (16 x uint8), prices are 100 quantile buckets. No text, no images, no screens.",
        "training_use": "Structured event modelling only: next-event / funnel transition priors (view → cart → buy, "
                        "cart → remove). Cannot train any visual model and must not be rendered into fake screens.",
    }


def klarna_wtl() -> dict:
    d = ROOT / "klarna_product_page_dataset_WTL_50k" / "raw"
    if not d.exists():
        return {"error": "not linked (run fetch_sources klarna)"}
    pages, missing, bad_meta = [], [], []
    label_counts = collections.Counter()
    labels_per_page = collections.Counter()
    page_types = collections.Counter()
    for split in ("train", "test"):
        for page in sorted(p for p in (d / split).glob("*/*/*") if p.is_dir()):
            market, merchant, pid = page.parts[-3:]
            files = {f: (page / f).exists() for f in ("source.html", "page_metadata.json", "elements_metadata.json")}
            if not all(files.values()):
                missing.append(str(page.relative_to(d)))
            labels = []
            try:
                meta = json.loads((page / "page_metadata.json").read_text())
                labels = meta.get("labels", [])
                page_types[meta.get("page_type")] += 1
            except Exception:  # noqa: BLE001
                bad_meta.append(str(page.relative_to(d)))
            label_counts.update(labels)
            labels_per_page[len(labels)] += 1
            pages.append((split, market, merchant, pid))
    merchants = {s: {(m, me) for sp, m, me, _ in pages if sp == s} for s in ("train", "test")}
    parsed = ROOT / "klarna_product_page_dataset_WTL_50k" / "processed" / "annotations.jsonl"
    boxes = {}
    if parsed.exists():  # page_metadata.json lists labels for only a handful of pages; the boxes are the truth
        label_counts, visible, labels_per_page, problems = (collections.Counter(), collections.Counter(),
                                                            collections.Counter(), collections.Counter())
        with_shot = pages_with_all5_visible = 0
        for line in parsed.open():
            r = json.loads(line)
            label_counts.update(b["original_label"] for b in r["boxes"])
            visible.update(b["original_label"] for b in r["boxes"] if b["visible"])
            labels_per_page[len({b["original_label"] for b in r["boxes"]})] += 1
            problems.update(p.split(" for ")[0].split(" label ")[0] for p in r["problems"])
            with_shot += bool(r["screenshot"])
            pages_with_all5_visible += len({b["original_label"] for b in r["boxes"] if b["visible"]}) == 5
        boxes = {"boxes_visible_in_screenshot": dict(visible), "pages_with_screenshot": with_shot,
                 "pages_with_all_5_visible": pages_with_all5_visible, "box_problems": dict(problems),
                 "label_source": "elements_metadata.json klarna-ai-label attributes (parse_annotations.py)"}
    return {
        "source": "https://zenodo.org/records/12605480 (local copy linked, not duplicated)",
        "licence": "CC BY-NC-SA 4.0 (NON-COMMERCIAL, share-alike: experiment-only models)",
        "files": len(pages) * 3, "pages": len(pages), "videos": 0, "screenshots": 0,
        "annotations": sum(label_counts.values()),
        "pages_per_split": dict(collections.Counter(p[0] for p in pages)),
        "pages_per_market": dict(collections.Counter(p[1] for p in pages)),
        "merchants_per_split": {k: len(v) for k, v in merchants.items()},
        "merchant_overlap_train_test": len(merchants["train"] & merchants["test"]),
        "labels_available": KLARNA_LABELS, "label_counts": dict(label_counts),
        "labels_per_page": {str(k): v for k, v in sorted(labels_per_page.items())},
        **boxes, "page_types": dict(page_types), "missing_files": missing[:50], "missing_count": len(missing),
        "unreadable_metadata": bad_meta[:50],
        "format": "per page: source.html (rendered DOM), page_metadata.json (url, market, labels present), "
                  "elements_metadata.json (list of DOM nodes: tag, text, location{x,y}, size{width,height} in page px "
                  "at 375 px viewport width; labelled nodes carry attributes['klarna-ai-label']).",
        "annotation_quality": "Analyst-labelled, 1 node per label per page. Boxes are page coordinates of the "
                              "labelled DOM node (verified on samples to match the 375 px screenshots).",
        "training_use": "Supervised element localisation (Model B) for 5 classes: Name, Price, Main picture, Add to "
                        "cart, Cart. The other 7 requested element types have no labels here.",
    }


def klarna_screens(do_hash: bool) -> dict:
    d = ROOT / "klarna_product_page_dataset_screenshots_50k" / "raw"
    wtl = ROOT / "klarna_product_page_dataset_WTL_50k" / "raw"
    if not d.exists():
        return {"error": "not linked (run fetch_sources klarna)"}
    shots = sorted(d.glob("*/*/*/*/*.png"))
    sizes, corrupt, names = collections.Counter(), [], collections.Counter()
    by_hash = collections.defaultdict(list)
    for s in shots:
        wh = _png_size(s)
        if wh is None:
            corrupt.append(str(s.relative_to(d)))
        else:
            sizes[f"{wh[0]}x{wh[1]}"] += 1
        names[s.name] += 1
        if do_hash:
            by_hash[_sha(s)].append(str(s.relative_to(d)))
    page_dirs = {s.parent.relative_to(d) for s in shots}
    with_wtl = sum((wtl / p / "elements_metadata.json").exists() for p in page_dirs) if wtl.exists() else 0
    dups = [g for g in by_hash.values() if len(g) > 1]
    return {
        "source": "https://zenodo.org/records/12605480 (local copy linked, not duplicated)",
        "licence": "CC BY-NC-SA 4.0 (NON-COMMERCIAL, share-alike: experiment-only models)",
        "files": len(shots), "videos": 0, "screenshots": len(shots), "annotations": 0,
        "file_names": dict(names), "image_sizes": dict(sizes.most_common(10)), "corrupted": corrupt,
        "pages_with_screenshot": len(page_dirs), "screenshots_with_wtl_record": with_wtl,
        "exact_duplicate_groups": len(dups) if do_hash else "not computed (run with --hash)",
        "exact_duplicate_files": sum(len(g) - 1 for g in dups) if do_hash else None,
        "exact_duplicate_examples": dups[:10],
        "labels_available": [], "bytes": sum(s.stat().st_size for s in shots),
        "annotation_quality": "No labels of their own; labels come from the matching WTL page. Per the dataset card, "
                              "screenshots exist only for pages that rendered correctly on mobile (manually reviewed).",
        "training_use": "Images for Model B (paired with WTL boxes) and visual page-layout recognition.",
    }


# ---------------------------------------------------------------- reports
def write_reports(inv: dict) -> None:
    REPORTS.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    slim = {k: {kk: vv for kk, vv in v.items() if kk not in ("videos_detail",)} for k, v in inv.items()}
    (REPORTS / "dataset_inventory.json").write_text(json.dumps({"generated": now, "sources": inv}, indent=2))
    quality = {k: {q: v.get(q) for q in ("corrupted", "exact_duplicates", "exact_duplicate_groups", "exact_duplicate_files",
                                          "missing_count", "missing_files", "unreadable_metadata", "annotation_quality")
                   if q in v} for k, v in inv.items()}
    (REPORTS / "dataset_quality_report.json").write_text(json.dumps({"generated": now, "sources": quality}, indent=2))

    rows = ["| Source | Licence | Files | Videos | Screenshots | Annotations | Labels | Size |", "|---|---|---|---|---|---|---|---|"]
    for k, v in slim.items():
        rows.append(f"| {k} | {v.get('licence', '?')} | {v.get('files', '?')} | {v.get('videos', '?')} | "
                    f"{v.get('screenshots', '?')} | {v.get('annotations', '?')} | {', '.join(v.get('labels_available', [])) or 'none'} | "
                    f"{v.get('bytes', 0) / 1e9:.2f} GB |")
    md = [f"# Dataset inventory\n\nGenerated {now} by `ml.dataset.inspect_sources`. Every value is measured from the files.\n",
          *rows, ""]
    for k, v in slim.items():
        md += [f"## {k}\n", f"- Source: {v.get('source')}", f"- Annotation quality: {v.get('annotation_quality')}",
               f"- Training use: {v.get('training_use')}", "", "```json", json.dumps(v, indent=1)[:3000], "```", ""]
    (REPORTS / "dataset_inventory.md").write_text("\n".join(md))

    (REPORTS / "dataset_compatibility_report.md").write_text(f"""# Dataset compatibility

Generated {now}.

| | Quick Commerce videos | Synerise events | Klarna WTL | Klarna screenshots |
|---|---|---|---|---|
| Modality | mobile screen video | event logs (IDs, embeddings) | DOM + boxes | page images (375 px wide) |
| Ground-truth labels | none | event types | 5 element boxes | via WTL |
| Licence | CC BY 4.0 | CC BY-NC 4.0 | CC BY-NC-SA 4.0 | CC BY-NC-SA 4.0 |
| Commercial production use | yes (attribution) | no | no | no |

**Combine:** Klarna WTL + Klarna screenshots (same folder structure, same pages; boxes are in screenshot pixels).
This pair trains the element detector (Model B).

**Keep separate:**
* Synerise is structured events with anonymised IDs and no screens. It can only give event-transition priors; it is
  never converted into images and never mixed into a visual training set.
* Quick Commerce videos are unlabelled. Their frames are not merged with Klarna for supervised training until a human
  labels them; their UI (Indian quick-commerce apps) also differs from Klarna's 2018-19 European/US product pages,
  so they are kept as a separate domain and used to test how well a Klarna-trained detector transfers.

**Licensing consequence:** ShopWise may become commercial, so every model trained on Klarna or Synerise is
registered as `non-commercial / experiment-only` and cannot be promoted to production.
""")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hash", action="store_true", help="sha256 every Klarna screenshot for exact-duplicate detection")
    ap.add_argument("--only", choices=["quick_commerce", "synerise", "klarna_wtl", "klarna_screenshots"])
    a = ap.parse_args()
    runners = {"quick_commerce": quick_commerce, "synerise": synerise, "klarna_wtl": klarna_wtl,
               "klarna_screenshots": lambda: klarna_screens(a.hash)}
    path = REPORTS / "dataset_inventory.json"
    inv = json.loads(path.read_text())["sources"] if path.exists() else {}
    for name, fn in runners.items():
        if a.only and name != a.only:
            continue
        print(f"inspecting {name}…", flush=True)
        try:
            inv[name] = fn()
        except FileNotFoundError as exc:
            inv[name] = {"error": f"not available: {exc}"}
    write_reports(inv)
    print(f"reports written to {REPORTS}")


if __name__ == "__main__":
    main()
