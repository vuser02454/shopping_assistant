"""Download or link the four ML data sources into shopwise/datasets/ (raw data is git-ignored).

    python -m ml.dataset.fetch_sources quick_commerce   # 23 MP4s from Hugging Face, sha256-verified (LFS oids)
    python -m ml.dataset.fetch_sources synerise         # RecSys 2025 code (git clone) + event data tarball
    python -m ml.dataset.fetch_sources klarna           # link the local Klarna folders (no 9-75 GB copies)
    python -m ml.dataset.fetch_sources all

Downloads resume (curl -C -). Each source gets a manifest.json (file, bytes, sha256) and LICENSE.md.
Data root: $SHOPWISE_DATASETS or shopwise/datasets. Klarna sources: $KLARNA_WTL_DIR / $KLARNA_SCREENSHOTS_DIR,
default ~/Downloads/<name>. Originals in Downloads are never moved or deleted.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tarfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(os.environ.get("SHOPWISE_DATASETS", Path(__file__).resolve().parents[3] / "datasets"))
DOWNLOADS = Path.home() / "Downloads"

QC_REPO = "vvijwal/Quick_Commerce_Grocery_App_Screen_Recording_Dataset"
QC_REV = "c80e364309b4b6323f27e1882571c3dfd2d1b23d"  # pinned revision inspected on 2026-11-28
SYNERISE_GIT = "https://github.com/Synerise/recsys2025.git"
SYNERISE_DATA = "https://data.recsys.synerise.com/dataset/challenge_dataset.tar.gz"

LICENSES = {
    "quick_commerce_screen_recordings": (
        "CC BY 4.0 — https://creativecommons.org/licenses/by/4.0/\n\n"
        f"Source: https://huggingface.co/datasets/{QC_REPO} (revision {QC_REV}).\n"
        "Attribution: Quick Commerce Grocery App Screen Recording Dataset (contacts listed in the dataset card: KGeN).\n"
        "Card restrictions: no tracking/surveillance of real users without consent; no extraction of payment or personal details.\n"),
    "synerise_recsys2025": (
        "Code: MIT (github.com/Synerise/recsys2025).\n"
        "Data: Universal Behavioral Modeling Dataset © 2025 Synerise SA, CC BY-NC 4.0 — "
        "https://creativecommons.org/licenses/by-nc/4.0/\n\n"
        "NON-COMMERCIAL. Models trained on this data are experiment-only and must never be promoted to production.\n"),
    "klarna_product_page_dataset_WTL_50k": (
        "CC BY-NC-SA 4.0 — https://creativecommons.org/licenses/by-nc-sa/4.0/\n\n"
        "Source: https://zenodo.org/records/12605480. Cite: Hotti et al., The Klarna Product Page Dataset, arXiv:2111.02168.\n"
        "NON-COMMERCIAL, SHARE-ALIKE. Models trained on this data are experiment-only and must never be promoted to production.\n"),
}
LICENSES["klarna_product_page_dataset_screenshots_50k"] = LICENSES["klarna_product_page_dataset_WTL_50k"]


def tilde(path: Path | str) -> str:
    """Path for manifests and logs, with the home folder shown as ~ (no user names in committed files)."""
    home = str(Path.home())
    return "~" + str(path)[len(home):] if str(path).startswith(home) else str(path)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def curl(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["curl", "-fL", "--retry", "5", "-C", "-", "-o", str(dest), url], check=True)


def write_meta(name: str, files: list[dict], extra: dict | None = None) -> None:
    d = ROOT / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "LICENSE.md").write_text(LICENSES[name])
    manifest = {"source": name, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "files": files, **(extra or {})}
    (d / "manifest.json").write_text(json.dumps(manifest, indent=2))


def quick_commerce() -> None:
    name = "quick_commerce_screen_recordings"
    out = ROOT / name / "raw"
    api = f"https://huggingface.co/api/datasets/{QC_REPO}/tree/{QC_REV}?recursive=true"
    tree = json.load(urllib.request.urlopen(api))
    files = []
    for item in tree:
        if item["type"] != "file" or item["path"] == ".gitattributes":
            continue
        dest = out / item["path"]
        expected = (item.get("lfs") or {}).get("oid")
        if not (dest.exists() and dest.stat().st_size == item["size"]):
            curl(f"https://huggingface.co/datasets/{QC_REPO}/resolve/{QC_REV}/{item['path']}", dest)
        digest = sha256(dest)
        ok = expected is None or digest == expected
        files.append({"file": item["path"], "bytes": dest.stat().st_size, "sha256": digest, "verified": ok})
        print(f"{'ok ' if ok else 'BAD'} {item['path']}")
        if not ok:
            raise SystemExit(f"checksum mismatch for {item['path']}: delete it and re-run")
    write_meta(name, files, {"repo": QC_REPO, "revision": QC_REV})


def synerise() -> None:
    name = "synerise_recsys2025"
    d = ROOT / name
    if not (d / "code" / ".git").exists():
        subprocess.run(["git", "clone", "--depth", "1", SYNERISE_GIT, str(d / "code")], check=True)
    tarball = d / "download" / "challenge_dataset.tar.gz"
    curl(SYNERISE_DATA, tarball)
    data = d / "data"
    if not data.exists():
        data.mkdir(parents=True)
        with tarfile.open(tarball) as tar:
            tar.extractall(data, filter="data")  # refuses absolute paths, links outside, devices
    files = [{"file": str(p.relative_to(d)), "bytes": p.stat().st_size, "sha256": sha256(p)}
             for p in sorted(data.rglob("*")) if p.is_file()]
    files.append({"file": str(tarball.relative_to(d)), "bytes": tarball.stat().st_size, "sha256": sha256(tarball)})
    commit = subprocess.run(["git", "-C", str(d / "code"), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    write_meta(name, files, {"code_commit": commit, "data_url": SYNERISE_DATA})


def klarna() -> None:
    for name, env in (("klarna_product_page_dataset_WTL_50k", "KLARNA_WTL_DIR"),
                      ("klarna_product_page_dataset_screenshots_50k", "KLARNA_SCREENSHOTS_DIR")):
        src = Path(os.environ.get(env, DOWNLOADS / name))
        d = ROOT / name
        d.mkdir(parents=True, exist_ok=True)
        if not src.is_dir():
            print(f"MISSING {name}: {src} not found (set {env} or restore the folder); skipped")
            continue
        link = d / "raw"
        if link.is_symlink() and link.resolve() != src.resolve():
            link.unlink()
        if not link.exists():
            link.symlink_to(src.resolve(), target_is_directory=True)
        # Integrity: count and size every file (hashing 40-75 GB is left to inspect_sources --hash).
        n = size = 0
        for p in src.rglob("*"):
            if p.is_file():
                n += 1
                size += p.stat().st_size
        write_meta(name, [], {"linked_from": tilde(src.resolve()), "file_count": n, "bytes": size})
        print(f"linked {name}: {n} files, {size / 1e9:.1f} GB")


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    for fn in {"quick_commerce": [quick_commerce], "synerise": [synerise], "klarna": [klarna],
               "all": [quick_commerce, synerise, klarna]}[which]:
        fn()
