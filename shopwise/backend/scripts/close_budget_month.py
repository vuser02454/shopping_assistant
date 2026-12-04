"""Writes the primary metric of experiment 2 (budget_adherence) for a finished month. Run on the 1st of each month.

For every enrolled customer with an active monthly budget whose month was tracked: 1 if confirmed spending ended at or
under the budget, else 0; sent to Flagsmith and copied to experiment_events. A customer-month is never written twice.
Usage: .venv/bin/python -m scripts.close_budget_month [--month 2026-11]
"""
import argparse
from datetime import date

from sqlalchemy import select

from app import db as dbmod
from app import services
from app.config import get_settings
from app.experiment import Experimentation
from app.models import BudgetPreference, Customer, now


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", help="YYYY-MM (default: last month)")
    args = ap.parse_args()
    today = now().date()
    month = date.fromisoformat(args.month + "-01") if args.month else services.bi.add_months(today.replace(day=1), -1)
    settings = get_settings()
    exp = Experimentation(settings)
    s = dbmod.session()
    written = 0
    for c in s.scalars(select(Customer).join(BudgetPreference, BudgetPreference.customer_id == Customer.id)
                       .where(BudgetPreference.monthly_budget.is_not(None))):
        r = services.close_budget_month(s, c, exp, settings, month)
        if r:
            written += 1
            print(f"{c.id}: {r}")
    exp.flush()
    exp.close()
    s.close()
    print(f"{written} customer-month(s) written for {month.isoformat()[:7]}")


if __name__ == "__main__":
    main()
