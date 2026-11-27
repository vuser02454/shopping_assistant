"""Live checks against the running Flagsmith instance configured in backend/.env.local.

Run: .venv/bin/python -m pytest -m live -q
Uses throwaway identifiers prefixed `livetest_`. These do create exposures in the
running experiment, so run this before a demo, then `scripts.bootstrap_flagsmith --fresh`.
"""

import uuid

import pytest

from app.config import Settings
from app.experiment import Experimentation, PERSONALIZED, TRADITIONAL
from app.flagsmith_admin import FlagsmithAdminClient

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def settings():
    s = Settings()
    if not (s.flagsmith_master_api_key and s.flagsmith_environment_key and s.flagsmith_experiment_id):
        pytest.skip("Flagsmith experiment not configured")
    try:
        FlagsmithAdminClient(s.flagsmith_api_url, s.flagsmith_master_api_key).health()
    except Exception:
        pytest.skip("Flagsmith not reachable")
    return s


def test_live__experiment_running(settings):
    fs = FlagsmithAdminClient(settings.flagsmith_api_url, settings.flagsmith_master_api_key)
    exp = fs.get_experiment(settings.flagsmith_environment_key, settings.flagsmith_experiment_id)
    assert exp["status"] == "running"


def test_live__assignment_is_sticky_and_both_variants_served(settings):
    exp = Experimentation(settings)
    try:
        seen = set()
        for i in range(30):
            ident = f"livetest_{uuid.uuid4().hex[:8]}_{i}"
            first, second = exp.assign(ident), exp.assign(ident)
            assert first == second and first.source == "flagsmith" and first.enrolled
            seen.add(first.variant)
        assert seen == {TRADITIONAL, PERSONALIZED}
        assert exp.track("product_engagement", "livetest_event") is True
        exp.flush()
    finally:
        exp.close()
