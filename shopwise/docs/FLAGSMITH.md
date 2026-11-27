# Flagsmith configuration

`scripts/bootstrap_flagsmith.py` sets up everything below and is idempotent. To do it by hand in the Flagsmith dashboard:

1. **Project**: "ShopWise AI". The self-hosted free plan allows one project per organisation, so the script renames the
   configured `FLAGSMITH_PROJECT_ID`. That uses the admin login, because organisation API keys cannot create or rename projects.
2. **Environment**: "ShopWise Development". Its client key becomes `FLAGSMITH_ENVIRONMENT_KEY`.
3. **Warehouse**: Environment settings → Warehouse → Flagsmith database (`warehouse_type: postgres`, `source: flagsmith_database`).
4. **Feature**: `recommendation_experience`, multivariate.
   - control value `traditional` (Variation A)
   - variation key and value `personalized` (Variation B)
5. **Metrics** (event name → aggregation):
   | Metric | Event | Aggregation |
   |---|---|---|
   | Product engagement (primary) | `product_engagement` | occurrence |
   | Recommendation CTR | `recommendation_click` | occurrence |
   | Add-to-cart rate | `add_to_cart` | occurrence |
   | Purchase conversion | `purchase` | occurrence |
   | Average order value | `order_value` (value = order total) | mean |
6. **Experiment**: "Real-Time Personalization vs Traditional Recommendations", 100% rollout, 50/50 split, all five
   metrics with expected direction *increase*. Start it, and put its id in `FLAGSMITH_EXPERIMENT_ID`.

## How the app uses it

- `Experimentation.assign(f"cust_{customer_id}")` calls `get_experiment_flag`. That evaluates the flag and records `$flag_exposure`.
  `flag.experiment.in_experiment` sets `enrolled`.
- Conversion events use `track_event(event, identifier=..., value=...)` with the same identifier.
- The SDK buffers events and flushes every 10 s. The API calls `close()` on shutdown.
- Opted-out customers are never evaluated, so they are never enrolled.
- Results come from the Admin API's `results/refresh` and `results` endpoints. Flagsmith computes the lift, credible interval,
  chance to win and SRM. ShopWise only applies the display rule: winner = chance to win ≥ 95% and an interval above zero.

`make fresh-experiment` completes the running experiment (keeping the control experience) and starts a new one with the
same flag and metrics. Use it to discard test traffic before a demo.
