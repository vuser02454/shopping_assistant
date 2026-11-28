"""Training configuration: one dataclass per model, exported next to every checkpoint."""

from __future__ import annotations

import json
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parents[1] / "models"


@dataclass
class ElementDetectorConfig:
    name: str = "element-detector"
    architecture: str = "fasterrcnn_mobilenet_v3_large_fpn"  # small, fast, COCO-pretrained (transfer learning)
    pretrained: str = "COCO_V1"
    classes: list[str] = field(default_factory=lambda: [
        "PRODUCT_NAME", "PRODUCT_PRICE", "PRODUCT_IMAGE", "ADD_TO_CART_BUTTON", "CART_ICON"])
    min_size: int = 375          # Klarna screenshots are 375 px wide: train at native resolution
    max_size: int = 2000
    batch_size: int = 4
    lr: float = 0.01
    momentum: float = 0.9
    weight_decay: float = 1e-4
    epochs: int = 12
    images_per_epoch: int = 6000  # random subset of train per epoch (full train set is ~24k)
    val_images: int = 1000        # fixed seeded subset for early stopping
    patience: int = 3
    seed: int = 20261128
    device: str = "mps"
    num_workers: int = 4
    data_sources: list[str] = field(default_factory=lambda: [
        "klarna_product_page_dataset_WTL_50k", "klarna_product_page_dataset_screenshots_50k"])
    licence: str = "CC BY-NC-SA 4.0 (training data) -> non-commercial, experiment-only"

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)


def seed_everything(seed: int) -> None:
    import numpy as np
    import torch

    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
