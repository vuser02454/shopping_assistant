"""Synerise structured-event model: predict the NEXT shopping event type from a client's recent events.

    .venv-ml/bin/python -m ml.training.train_events [--clients 150000] [--version v1]

Why: a temporal prior for screen-activity validation (e.g. a purchase with no cart activity before it is unusual).
It never sees screens and is never turned into images.

Data: Synerise RecSys 2025 events (page_visit, search_query, add_to_cart, remove_from_cart, product_buy), mapped to
PRODUCT_VIEWED / PRODUCT_SEARCHED / ADDED_TO_CART / REMOVED_FROM_CART / PURCHASE_CONFIRMED.
Sample: clients whose id hashes into the sample (deterministic). Split BY CLIENT (70/15/15), so no client's
history appears in two splits. Features per position: last 5 event types, log time gaps, counts of each type in the
client's previous 20 events, hour of day. Model: sklearn HistGradientBoostingClassifier (fast on CPU, handles
imbalance with class weights). Compared against a majority-class baseline and a first-order Markov baseline.

Artifacts: ml/models/metadata/event-transition-<version>/{model.joblib, config.json, metrics.json}
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds

from ml.dataset.fetch_sources import ROOT, tilde
from ml.dataset.normalize_labels import SYNERISE_ACTIVITY
from ml.evaluation.metrics import classification_report
from ml.training.config import MODELS_DIR

DATA = ROOT / "synerise_recsys2025" / "data" / "input"
TYPES = ["page_visit", "search_query", "add_to_cart", "remove_from_cart", "product_buy"]
LABELS = [SYNERISE_ACTIVITY[t] for t in TYPES]
SEED, HIST, WINDOW = 20261128, 5, 20


def load_events(modulus: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(client_id, timestamp_seconds, type_index) sorted by client then time."""
    cols = []
    for k, t in enumerate(TYPES):
        d = ds.dataset(DATA / f"{t}.parquet")
        flt = pc.equal(pc.remainder(pc.abs(pc.multiply(ds.field("client_id"), pa.scalar(2654435761, pa.int64()))), modulus), 0)
        tbl = d.to_table(columns=["client_id", "timestamp"], filter=flt)
        cols.append((tbl.column("client_id").to_numpy(), tbl.column("timestamp").cast(pa.int64()).to_numpy() // 1_000_000_000,
                     np.full(len(tbl), k, dtype=np.int8)))
        print(f"{t}: {len(tbl):,} sampled events", flush=True)
    c = np.concatenate([x[0] for x in cols])
    ts = np.concatenate([x[1] for x in cols])
    ty = np.concatenate([x[2] for x in cols])
    order = np.lexsort((ty, ts, c))
    return c[order], ts[order], ty[order]


def featurize(c: np.ndarray, ts: np.ndarray, ty: np.ndarray, max_per_client: int = 200):
    """One row per event that has at least one previous event of the same client; target = that event's type."""
    X, y, groups = [], [], []
    starts = np.flatnonzero(np.r_[True, c[1:] != c[:-1]])
    ends = np.r_[starts[1:], len(c)]
    for s, e in zip(starts, ends):
        if e - s < 2:
            continue
        idx = range(s + 1, e)
        if e - s - 1 > max_per_client:  # cap very active clients so they do not dominate
            idx = range(e - max_per_client, e)
        for i in idx:
            prev = ty[max(s, i - HIST):i][::-1]
            hist = np.full(HIST, -1, dtype=np.int16)
            hist[:len(prev)] = prev
            gaps = np.zeros(HIST, dtype=np.float32)
            for j in range(min(HIST, i - s)):
                gaps[j] = np.log1p(max(0, ts[i - j] - ts[i - j - 1]))
            w = ty[max(s, i - WINDOW):i]
            counts = np.bincount(w, minlength=len(TYPES)).astype(np.float32)
            hour = (ts[i - 1] // 3600) % 24  # hour of the PREVIOUS event (the next one's time is unknown at prediction)
            X.append(np.concatenate([hist, gaps, counts, [hour, i - s]]))
            y.append(ty[i])
            groups.append(c[s])
    return np.asarray(X, dtype=np.float32), np.asarray(y, dtype=np.int8), np.asarray(groups)


def split_by_client(groups: np.ndarray) -> np.ndarray:
    u = np.unique(groups)
    rng = np.random.default_rng(SEED)
    r = dict(zip(u.tolist(), rng.random(len(u)).tolist()))
    v = np.array([r[g] for g in groups.tolist()])
    return np.where(v < 0.70, 0, np.where(v < 0.85, 1, 2))  # 0 train, 1 val, 2 test


def markov_baseline(Xtr, ytr, Xte) -> np.ndarray:
    prev_tr, prev_te = Xtr[:, 0].astype(int), Xte[:, 0].astype(int)
    table = {}
    for p in np.unique(prev_tr):
        table[p] = np.bincount(ytr[prev_tr == p], minlength=len(TYPES)).argmax()
    fallback = np.bincount(ytr, minlength=len(TYPES)).argmax()
    return np.array([table.get(p, fallback) for p in prev_te])


def main() -> None:
    from joblib import dump
    from sklearn.ensemble import HistGradientBoostingClassifier

    ap = argparse.ArgumentParser()
    ap.add_argument("--modulus", type=int, default=40, help="keep clients whose hash %% modulus == 0 (40 -> ~2.5%%)")
    ap.add_argument("--version", default="v1")
    a = ap.parse_args()
    t0 = time.time()
    c, ts, ty = load_events(a.modulus)
    X, y, g = featurize(c, ts, ty)
    part = split_by_client(g)
    tr, va, te = (part == 0), (part == 1), (part == 2)
    print(f"{len(y):,} examples from {len(np.unique(g)):,} clients; train {tr.sum():,} val {va.sum():,} test {te.sum():,}", flush=True)

    counts = np.bincount(y[tr], minlength=len(TYPES))
    weights = (len(y[tr]) / (len(TYPES) * np.maximum(counts, 1)))[y[tr]]
    model = HistGradientBoostingClassifier(learning_rate=0.1, early_stopping=False,
                                           categorical_features=list(range(HIST)), random_state=SEED)
    # choose the number of boosting rounds on the client-disjoint validation split
    best, best_it = -1.0, 0
    Xp = X.copy()
    Xp[:, :HIST] = np.where(Xp[:, :HIST] < 0, len(TYPES), Xp[:, :HIST])  # "no previous event" category
    for it in (50, 100, 200, 300):
        model.set_params(max_iter=it)
        model.fit(Xp[tr], y[tr], sample_weight=weights)
        f1 = classification_report([LABELS[i] for i in y[va]], [LABELS[i] for i in model.predict(Xp[va])], LABELS)["macro_f1"]
        print(f"max_iter {it}: val macro-F1 {f1}", flush=True)
        if f1 > best:
            best, best_it = f1, it
    model.set_params(max_iter=best_it)
    model.fit(Xp[tr], y[tr], sample_weight=weights)

    t1 = time.perf_counter()
    pred = model.predict(Xp[te])
    per_row_ms = (time.perf_counter() - t1) * 1000 / max(1, te.sum())
    lab = lambda arr: [LABELS[i] for i in arr]  # noqa: E731
    majority = np.full(te.sum(), np.bincount(y[tr]).argmax())
    metrics = {
        "model": classification_report(lab(y[te]), lab(pred), LABELS),
        "baseline_majority": classification_report(lab(y[te]), lab(majority), LABELS),
        "baseline_markov": classification_report(lab(y[te]), lab(markov_baseline(Xp[tr], y[tr], Xp[te])), LABELS),
        "inference_ms_per_example": round(per_row_ms, 4), "best_max_iter": best_it,
        "examples": {"train": int(tr.sum()), "val": int(va.sum()), "test": int(te.sum())},
        "clients": int(len(np.unique(g))), "train_class_counts": dict(zip(LABELS, counts.tolist())),
        "seconds": round(time.time() - t0, 1)}
    out = MODELS_DIR / "metadata" / f"event-transition-{a.version}"
    out.mkdir(parents=True, exist_ok=True)
    dump(model, out / "model.joblib")
    (out / "config.json").write_text(json.dumps({
        "name": "event-transition", "version": a.version, "architecture": "HistGradientBoostingClassifier",
        "features": [f"prev_type_{k}" for k in range(1, HIST + 1)] + [f"log_gap_{k}" for k in range(1, HIST + 1)]
                    + [f"count_{t}_last{WINDOW}" for t in TYPES] + ["hour_prev_event", "position_in_history"],
        "classes": LABELS, "client_sample_modulus": a.modulus, "split": "by client 70/15/15", "seed": SEED,
        "data_sources": ["synerise_recsys2025"], "licence": "CC BY-NC 4.0 (training data) -> non-commercial, experiment-only"}, indent=2))
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2))
    for k in ("model", "baseline_majority", "baseline_markov"):
        print(k, "accuracy", metrics[k]["accuracy"], "macro-F1", metrics[k]["macro_f1"])
    print(f"saved {tilde(out)}")


if __name__ == "__main__":
    main()
