"""Flagsmith A/B experiment: Real-Time Personalization vs Traditional Recommendations.

Feature `recommendation_experience` (multivariate):
  control value  "traditional"  -> Variation A, popularity-based
  variation key  "personalized" -> Variation B, AI-personalized

`get_experiment_flag` evaluates the flag for a stable identifier and records
the `$flag_exposure` event. Conversion events go through `track_event` with
the same identifier. Flagsmith computes all results; ShopWise only displays them.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

from app.config import Settings

log = logging.getLogger("shopwise.experiment")

TRADITIONAL, PERSONALIZED = "traditional", "personalized"

# Events sent to Flagsmith (also the metric event names created by the bootstrap script).
EVENT_ENGAGEMENT = "product_engagement"  # primary: click, wishlist or add-to-cart on a recommended product
EVENT_REC_CLICK = "recommendation_click"
EVENT_ADD_TO_CART = "add_to_cart"
EVENT_PURCHASE = "purchase"
EVENT_ORDER_VALUE = "order_value"  # value = order total, aggregated as mean


@dataclass(frozen=True)
class Assignment:
    variant: str
    enrolled: bool  # True only when Flagsmith says the identity is in the running experiment
    source: str  # flagsmith | default | opted_out


class Experimentation:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = None
        self._lock = threading.Lock()

    @property
    def configured(self) -> bool:
        return bool(self.settings.flagsmith_enabled and self.settings.flagsmith_environment_key)

    def client(self):
        if not self.configured:
            return None
        with self._lock:
            if self._client is None:
                from flagsmith import EventProcessorConfig, Flagsmith

                base = self.settings.flagsmith_api_url.rstrip("/")
                self._client = Flagsmith(
                    environment_key=self.settings.flagsmith_environment_key,
                    api_url=f"{base}/api/v1/",
                    enable_events=True,
                    event_processor_config=EventProcessorConfig(events_api_url=f"{base}/api/"),
                )
        return self._client

    def assign(self, identifier: str) -> Assignment:
        client = self.client()
        if client is None:
            return Assignment(PERSONALIZED, False, "default")
        try:
            flag = client.get_experiment_flag(self.settings.flagsmith_feature_name, identifier=identifier)
        except Exception as exc:
            log.warning("Flagsmith evaluation failed, using personalized default: %s", exc)
            return Assignment(PERSONALIZED, False, "default")
        variant = PERSONALIZED if str(getattr(flag, "value", "")) == PERSONALIZED else TRADITIONAL
        experiment = getattr(flag, "experiment", None)
        return Assignment(variant, bool(experiment and experiment.in_experiment), "flagsmith")

    def track(self, event: str, identifier: str, value: float | None = None) -> bool:
        client = self.client()
        if client is None:
            return False
        try:
            client.track_event(event, identifier=identifier, value=value)
            return True
        except Exception as exc:
            log.warning("Flagsmith track_event failed: %s", exc)
            return False

    def flush(self) -> None:
        if self._client is not None:
            self._client.flush_events()

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None
