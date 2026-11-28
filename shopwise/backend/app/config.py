from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env.local", ROOT / ".env"), extra="ignore")

    database_url: str = "postgresql+psycopg://shopwise:shopwise@localhost:5434/shopwise"
    cors_origins: str = "http://localhost:3000"
    admin_token: str = ""  # required for /admin/* routes

    # Flagsmith (server-side only).
    flagsmith_api_url: str = "http://localhost:8000"
    flagsmith_master_api_key: str = ""
    flagsmith_environment_key: str = ""  # ShopWise AI environment, written by scripts/bootstrap_flagsmith.py
    flagsmith_experiment_id: int | None = None
    flagsmith_feature_name: str = "recommendation_experience"
    flagsmith_enabled: bool = True
    # Second experiment: Shopping Intelligence (A) vs Shopping + Budget Intelligence (B). Created by
    # `scripts/bootstrap_flagsmith.py --budget-experiment` and NOT started until someone reviews and starts it.
    flagsmith_budget_feature_name: str = "budget_intelligence_experience"
    flagsmith_budget_experiment_id: int | None = None
    budget_experiment_version: str = "v1"
    # Development / QA only (env var, never settable by a request): force a variant to test both interfaces.
    budget_experiment_force: str = ""

    # Google Gemini. Without a key, explanations use deterministic templates and say so.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    # Interest-engine weights (configurable; see docs/ARCHITECTURE.md).
    weight_purchase: float = 10
    weight_add_to_cart: float = 8
    weight_wishlist: float = 6
    weight_search: float = 5
    weight_click: float = 4
    weight_view: float = 2
    weight_remove_from_cart: float = -3
    weight_skip: float = -0.5


@lru_cache
def get_settings() -> Settings:
    return Settings()
