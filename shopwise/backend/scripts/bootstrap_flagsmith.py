"""Create the ShopWise AI experiment in Flagsmith (idempotent).

Needs FLAGSMITH_API_URL and FLAGSMITH_MASTER_API_KEY (organisation API key) in
backend/.env.local. Creates:

  project      "ShopWise AI" with a "ShopWise Development" environment
  warehouse    Flagsmith-database warehouse connection (event store)
  feature      recommendation_experience (multivariate)
                 control   = "traditional"   Variation A
                 variation = "personalized"  Variation B
  metrics      product_engagement (primary), recommendation_click, add_to_cart,
               purchase (occurrence) and order_value (mean)
  experiment   "Real-Time Personalization vs Traditional Recommendations", 50/50, started

Writes FLAGSMITH_ENVIRONMENT_KEY and FLAGSMITH_EXPERIMENT_ID to .env.local.
Usage: .venv/bin/python -m scripts.bootstrap_flagsmith [--no-start] [--fresh]
"""

from __future__ import annotations

import argparse
import os
import sys

import httpx

from app.config import ROOT
from app.experiment import (
    EVENT_ADD_TO_CART,
    EVENT_ENGAGEMENT,
    EVENT_ORDER_VALUE,
    EVENT_PURCHASE,
    EVENT_REC_CLICK,
    PERSONALIZED,
    SHOPPING,
    SHOPPING_BUDGET,
    TRADITIONAL,
)
from app.flagsmith_admin import FlagsmithAdminClient

ENV_FILE = ROOT / ".env.local"
# Experiment 2. Created by --budget-experiment and NOT started (needs review); --start-budget-experiment starts it.
BUDGET_FEATURE = "budget_intelligence_experience"
BUDGET_EXPERIMENT = "ShopWise Shopping vs Budget Intelligence"
BUDGET_METRICS = [  # (name, event, aggregation, description); the first is the primary metric
    ("ShopWise · Budget adherence", "budget_adherence", "mean",
     "Share of customer-months with an active budget that ended at or under it (value 1 / 0; primary)"),
    ("ShopWise · Budget dashboard visits", "budget_dashboard_view", "occurrence", "Opened the Budget dashboard"),
    ("ShopWise · Budget tips viewed", "budget_tip_view", "occurrence", "Saw a conditional budget tip"),
    ("ShopWise · Budget tips acted on", "budget_tip_action", "occurrence", "Followed a budget tip's action"),
    ("ShopWise · Favourite product clicks", "favourite_click", "occurrence", "Opened a favourite product"),
    ("ShopWise · Related product clicks", "related_click", "occurrence", "Opened a related product link"),
]
PROJECT, ENVIRONMENT, FEATURE = "ShopWise AI", "ShopWise Development", "recommendation_experience"
EXPERIMENT = "Real-Time Personalization vs Traditional Recommendations"
METRICS = [
    ("ShopWise · Product engagement", EVENT_ENGAGEMENT, "occurrence",
     "Clicked, wishlisted or added a recommended product to the cart (primary)"),
    ("ShopWise · Recommendation CTR", EVENT_REC_CLICK, "occurrence", "Clicked a recommended product"),
    ("ShopWise · Add-to-cart rate", EVENT_ADD_TO_CART, "occurrence", "Added a recommended product to the cart"),
    ("ShopWise · Purchase conversion", EVENT_PURCHASE, "occurrence", "Completed a checkout"),
    ("ShopWise · Average order value", EVENT_ORDER_VALUE, "mean", "Order total in INR"),
]


def read_env() -> dict[str, str]:
    values = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, _, v = line.partition("=")
                values[k.strip()] = v.strip()
    return values


def write_env(values: dict[str, str]) -> None:
    ENV_FILE.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
    os.chmod(ENV_FILE, 0o600)


def admin_token(env: dict[str, str]) -> str:
    if not env.get("FLAGSMITH_ADMIN_EMAIL") or not env.get("FLAGSMITH_ADMIN_PASSWORD"):
        sys.exit("Creating a project needs FLAGSMITH_ADMIN_EMAIL / FLAGSMITH_ADMIN_PASSWORD in .env.local")
    r = httpx.post(f"{env.get('FLAGSMITH_API_URL', 'http://localhost:8000')}/api/v1/auth/login/",
                   json={"email": env["FLAGSMITH_ADMIN_EMAIL"], "password": env["FLAGSMITH_ADMIN_PASSWORD"]}, timeout=30)
    if r.status_code != 200:
        sys.exit(f"Flagsmith login failed: HTTP {r.status_code}")
    return r.json()["key"]


def token_request(env: dict[str, str], token: str, method: str, path: str, body: dict) -> dict:
    r = httpx.request(method, f"{env.get('FLAGSMITH_API_URL', 'http://localhost:8000')}{path}", json=body,
                   headers={"Authorization": f"Token {token}"}, timeout=30)
    if r.status_code >= 400:
        sys.exit(f"{method} {path} failed: HTTP {r.status_code} {r.text[:300]}")
    return r.json()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-start", action="store_true")
    parser.add_argument("--fresh", action="store_true",
                        help="complete the current experiment (keeping the control experience) and start a new one")
    parser.add_argument("--budget-experiment", action="store_true",
                        help="create experiment 2 (Shopping vs Budget Intelligence) without starting it")
    parser.add_argument("--start-budget-experiment", action="store_true",
                        help="start experiment 2 (only after both variants passed testing and the set-up was reviewed)")
    args = parser.parse_args()
    env = read_env()
    if not env.get("FLAGSMITH_MASTER_API_KEY"):
        sys.exit("FLAGSMITH_MASTER_API_KEY missing from backend/.env.local")
    fs = FlagsmithAdminClient(env.get("FLAGSMITH_API_URL", "http://localhost:8000"), env["FLAGSMITH_MASTER_API_KEY"])
    if not fs.health().get("experimentation_enabled"):
        sys.exit("Flagsmith reports experimentation_enabled: false")

    org = fs.list_organisations()[0]
    project = next((p for p in fs.list_projects(org["id"]) if p["name"] == PROJECT), None)
    if project is None and env.get("FLAGSMITH_PROJECT_ID"):
        # The self-hosted free plan allows one project per organisation: reuse the configured
        # project (the archived ShipSafe demo's) and rename it. Organisation API keys cannot
        # create or rename projects, so this step uses the local admin user's token.
        token = admin_token(env)
        project = token_request(env, token, "PATCH", f"/api/v1/projects/{env['FLAGSMITH_PROJECT_ID']}/",
                                {"name": PROJECT})
        print(f"Renamed project {project['id']} to {PROJECT}")
    elif project is None:
        project = token_request(env, admin_token(env), "POST", "/api/v1/projects/",
                                {"name": PROJECT, "organisation": org["id"]})
    env["FLAGSMITH_PROJECT_ID"] = str(project["id"])
    environment = next((e for e in fs.list_environments(project["id"]) if e["name"] == ENVIRONMENT), None) \
        or fs.create_environment(project["id"], ENVIRONMENT)
    key = environment["api_key"]
    warehouse = fs.ensure_flagsmith_database_warehouse(key)
    print(f"Project {project['name']} (id {project['id']}), environment {ENVIRONMENT}, warehouse {warehouse['status']}")

    feature = fs.find_feature(project["id"], FEATURE) or fs.create_multivariate_feature(
        project["id"], name=FEATURE, control_value=TRADITIONAL,
        description="ShopWise AI recommendation experience: traditional (A) vs personalized (B)",
    )
    option = next((o for o in fs.list_variations(project["id"], feature["id"]) if o.get("key") == PERSONALIZED), None) \
        or fs.add_variation(project["id"], feature["id"], key=PERSONALIZED, value=PERSONALIZED)
    print(f"Feature {FEATURE} (id {feature['id']}), variation {PERSONALIZED} (option {option['id']})")

    if args.budget_experiment or args.start_budget_experiment:
        budget_experiment(fs, project, key, env, start=args.start_budget_experiment)
        write_env(env)
        print(f"Wrote {ENV_FILE} (mode 600)")
        return

    existing_metrics = {m["definition"]["event"]: m for m in fs.list_metrics(key)}
    metric_ids = []
    for name, event, aggregation, description in METRICS:
        metric = existing_metrics.get(event) or fs.create_metric(
            key, name=name, event=event, aggregation=aggregation, description=description)
        metric_ids.append(metric["id"])
    print(f"Metrics: {metric_ids} (primary: {EVENT_ENGAGEMENT})")

    experiment = next((x for x in fs.list_experiments(key)
                       if x["name"] == EXPERIMENT and x["status"] != "completed"), None)
    if experiment and args.fresh:
        if experiment["status"] == "running":
            fs.complete_experiment(key, experiment["id"], decision="control")
        print(f"Completed experiment {experiment['id']} so a fresh one can start")
        experiment = None
    if experiment is None:
        experiment = fs.create_experiment(
            key, feature_id=feature["id"], name=EXPERIMENT, control_value=TRADITIONAL,
            hypothesis="Recommendations that adapt to a customer's current interests increase product engagement "
                       "over popularity-based recommendations.",
            metrics=[{"metric": mid, "expected_direction": "increase"} for mid in metric_ids],
            variation_allocations=[{"multivariate_feature_option": option["id"], "percentage_allocation": 50}],
        )
    if experiment["status"] != "running" and not args.no_start:
        experiment = fs.start_experiment(key, experiment["id"])
    print(f"Experiment '{EXPERIMENT}' (id {experiment['id']}) status={experiment['status']}")

    env["FLAGSMITH_ENVIRONMENT_KEY"] = key
    env["FLAGSMITH_EXPERIMENT_ID"] = str(experiment["id"])
    write_env(env)
    print(f"Wrote {ENV_FILE} (mode 600)")


def budget_experiment(fs: FlagsmithAdminClient, project: dict, key: str, env: dict[str, str], *, start: bool) -> None:
    """Separate feature and experiment; the recommendation experiment is not touched. Until it is started nobody is
    enrolled, and the app then shows everyone the full experience (Shopping + Budget)."""
    feature = fs.find_feature(project["id"], BUDGET_FEATURE) or fs.create_multivariate_feature(
        project["id"], name=BUDGET_FEATURE, control_value=SHOPPING,
        description="ShopWise intelligence: shopping (A) vs shopping + budget (B). Screen recording is identical in both.")
    option = next((o for o in fs.list_variations(project["id"], feature["id"]) if o.get("key") == SHOPPING_BUDGET), None) \
        or fs.add_variation(project["id"], feature["id"], key=SHOPPING_BUDGET, value=SHOPPING_BUDGET)
    existing = {m["definition"]["event"]: m for m in fs.list_metrics(key)}
    metric_ids = [(existing.get(ev) or fs.create_metric(key, name=n, event=ev, aggregation=agg, description=d))["id"]
                  for n, ev, agg, d in BUDGET_METRICS]
    experiment = next((x for x in fs.list_experiments(key) if x["name"] == BUDGET_EXPERIMENT and x["status"] != "completed"), None)
    if experiment is None:
        experiment = fs.create_experiment(
            key, feature_id=feature["id"], name=BUDGET_EXPERIMENT, control_value=SHOPPING,
            hypothesis="Adding budget intelligence (monthly and yearly spending, budget progress and conditional tips) to "
                       "the shopping intelligence from screen recording increases the share of customers who end the "
                       "month within their budget.",
            metrics=[{"metric": mid, "expected_direction": "increase"} for mid in metric_ids],
            variation_allocations=[{"multivariate_feature_option": option["id"], "percentage_allocation": 50}],
        )
    if start and experiment["status"] != "running":
        experiment = fs.start_experiment(key, experiment["id"])
    env["FLAGSMITH_BUDGET_EXPERIMENT_ID"] = str(experiment["id"])
    print(f"Feature {BUDGET_FEATURE} (id {feature['id']}), metrics {metric_ids} (primary: budget_adherence)")
    print(f"Experiment '{BUDGET_EXPERIMENT}' (id {experiment['id']}) status={experiment['status']}"
          + ("" if start else "  (not started: review, then run with --start-budget-experiment)"))


if __name__ == "__main__":
    main()
