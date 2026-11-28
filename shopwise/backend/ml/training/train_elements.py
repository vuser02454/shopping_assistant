"""Train Model B, the shopping-interface element detector, on Klarna screenshots + WTL boxes.

    PYTORCH_ENABLE_MPS_FALLBACK=1 .venv-ml/bin/python -m ml.training.train_elements [--version v1] [--epochs 12] ...

Transfer learning: torchvision Faster R-CNN with a MobileNetV3-Large FPN backbone, COCO-pretrained, new 5-class head.
Chosen for size (~19M params) and CPU/MPS latency, not popularity; trains at the screenshots' native 375 px width.
Each epoch samples --images-per-epoch train pages (seeded); validation on a fixed seeded subset of the merchant-
disjoint val split; best checkpoint by val mAP@0.5; early stopping after --patience epochs without improvement.

Artifacts: ml/models/element_detection/<version>/{model.pt, config.json, classes.json, train_log.jsonl, val_metrics.json}
The test split is never touched here (see ml.evaluation.evaluate).
"""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from dataclasses import asdict

import torch
from PIL import Image
from torch.utils.data import DataLoader, Dataset
from torchvision.models.detection import FasterRCNN_MobileNet_V3_Large_FPN_Weights, fasterrcnn_mobilenet_v3_large_fpn
from torchvision.models.detection.faster_rcnn import FastRCNNPredictor
from torchvision.transforms.functional import pil_to_tensor

from ml.dataset.fetch_sources import ROOT, tilde
from ml.evaluation.detection import evaluate_detector
from ml.training.config import MODELS_DIR, ElementDetectorConfig, seed_everything

SPLITS = ROOT / "klarna_product_page_dataset_WTL_50k" / "processed"
SHOTS = ROOT / "klarna_product_page_dataset_screenshots_50k" / "raw"


def load_split(name: str) -> list[dict]:
    return [json.loads(line) for line in (SPLITS / f"{name}.jsonl").open()]


class KlarnaElements(Dataset):
    def __init__(self, samples: list[dict], classes: list[str]):
        self.samples, self.idx = samples, {c: i + 1 for i, c in enumerate(classes)}  # 0 = background

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, i: int):
        s = self.samples[i]
        img = pil_to_tensor(Image.open(SHOTS / s["image"]).convert("RGB")).float() / 255.0
        boxes = [b for b in s["boxes"] if b["label"] in self.idx]
        target = {"boxes": torch.tensor([b["xyxy"] for b in boxes], dtype=torch.float32).reshape(-1, 4),
                  "labels": torch.tensor([self.idx[b["label"]] for b in boxes], dtype=torch.int64)}
        return img, target


def collate(batch):
    return tuple(zip(*batch))


def build_model(cfg: ElementDetectorConfig, pretrained: bool = True):
    weights = FasterRCNN_MobileNet_V3_Large_FPN_Weights.COCO_V1 if pretrained else None
    model = fasterrcnn_mobilenet_v3_large_fpn(weights=weights, min_size=cfg.min_size, max_size=cfg.max_size)
    in_features = model.roi_heads.box_predictor.cls_score.in_features
    model.roi_heads.box_predictor = FastRCNNPredictor(in_features, len(cfg.classes) + 1)
    return model


def predictor(model, classes: list[str], device: str):
    @torch.no_grad()
    def predict(sample: dict) -> list[dict]:
        img = pil_to_tensor(Image.open(SHOTS / sample["image"]).convert("RGB")).float().div(255).to(device)
        out = model([img])[0]
        return [{"label": classes[int(lab) - 1], "score": float(sc), "xyxy": [float(v) for v in box]}
                for box, lab, sc in zip(out["boxes"].cpu(), out["labels"].cpu(), out["scores"].cpu())]
    return predict


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="v1")
    for f in ("epochs", "images_per_epoch", "val_images", "batch_size", "patience", "num_workers"):
        ap.add_argument(f"--{f.replace('_', '-')}", type=int)
    ap.add_argument("--lr", type=float)
    ap.add_argument("--device")
    a = ap.parse_args()
    cfg = ElementDetectorConfig(**{k: v for k, v in vars(a).items() if k != "version" and v is not None})
    if cfg.device == "mps" and not torch.backends.mps.is_available():
        cfg.device = "cpu"
    seed_everything(cfg.seed)
    out = MODELS_DIR / "element_detection" / f"{cfg.name}-{a.version}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "config.json").write_text(cfg.to_json())
    (out / "classes.json").write_text(json.dumps({"0": "__background__", **{str(i + 1): c for i, c in enumerate(cfg.classes)}}, indent=2))

    train, val = load_split("train"), load_split("val")
    val_sub = random.Random(cfg.seed).sample(val, min(cfg.val_images, len(val)))
    model = build_model(cfg).to(cfg.device)
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.SGD(params, lr=cfg.lr, momentum=cfg.momentum, weight_decay=cfg.weight_decay)
    steps_per_epoch = math.ceil(cfg.images_per_epoch / cfg.batch_size)
    total = steps_per_epoch * cfg.epochs
    warmup = min(500, steps_per_epoch)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: (s + 1) / warmup if s < warmup else 0.5 * (1 + math.cos(math.pi * (s - warmup) / max(1, total - warmup))))

    log = (out / "train_log.jsonl").open("a")
    best, bad, rng = -1.0, 0, random.Random(cfg.seed)
    for epoch in range(1, cfg.epochs + 1):
        model.train()
        subset = rng.sample(train, min(cfg.images_per_epoch, len(train)))
        loader = DataLoader(KlarnaElements(subset, cfg.classes), batch_size=cfg.batch_size, shuffle=True,
                            num_workers=cfg.num_workers, collate_fn=collate, persistent_workers=False)
        t0, running = time.time(), []
        for step, (imgs, targets) in enumerate(loader, 1):
            imgs = [i.to(cfg.device) for i in imgs]
            targets = [{k: v.to(cfg.device) for k, v in t.items()} for t in targets]
            losses = model(imgs, targets)
            loss = sum(losses.values())
            if not torch.isfinite(loss):
                raise SystemExit(f"non-finite loss at epoch {epoch} step {step}: {losses}")
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(params, 10.0)
            opt.step()
            sched.step()
            running.append(loss.item())
            if step % 100 == 0:
                print(f"epoch {epoch} step {step}/{steps_per_epoch} loss {sum(running[-100:]) / len(running[-100:]):.4f} "
                      f"{(time.time() - t0) / step:.2f}s/step", flush=True)
        model.eval()
        val_metrics = evaluate_detector(predictor(model, cfg.classes, cfg.device), val_sub, cfg.classes)
        rec = {"epoch": epoch, "train_loss": round(sum(running) / len(running), 4), "val_map50": val_metrics["map50"],
               "val_top1": val_metrics["mean_top1_hit_rate"], "lr": sched.get_last_lr()[0],
               "epoch_seconds": round(time.time() - t0, 1)}
        log.write(json.dumps(rec) + "\n")
        log.flush()
        print(rec, flush=True)
        if val_metrics["map50"] > best:
            best, bad = val_metrics["map50"], 0
            torch.save({"state_dict": model.state_dict(), "config": asdict(cfg), "epoch": epoch}, out / "model.pt")
            (out / "val_metrics.json").write_text(json.dumps({"epoch": epoch, **val_metrics}, indent=2))
        else:
            bad += 1
            if bad >= cfg.patience:
                print(f"early stopping at epoch {epoch} (best val mAP50 {best:.4f})")
                break
    print(f"best val mAP50 {best:.4f}; checkpoint {tilde(out / 'model.pt')}")


if __name__ == "__main__":
    main()
