import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app import db as dbmod
from app.config import Settings
from app.db import Base
from app.experiment import Assignment, PERSONALIZED, TRADITIONAL

TEST_URL = "postgresql+psycopg://shopwise:shopwise@localhost:5434/shopwise_test"


class FakeExperiment:
    """Stands in for Flagsmith: deterministic variant per identifier, records tracked events."""

    configured = True

    def __init__(self):
        self.tracked: list[tuple[str, str, float | None]] = []
        self.force: str | None = None

    def assign(self, identifier):
        variant = self.force or (PERSONALIZED if hash(identifier) % 2 else TRADITIONAL)
        return Assignment(variant, True, "flagsmith")

    def assign_feature(self, feature, identifier, *, control, variation, default):
        """Second experiment: deterministic per identifier (stable), or forced with force_budget."""
        forced = getattr(self, "force_budget", None)
        if forced == "not_enrolled":
            return Assignment(default, False, "flagsmith")
        variant = forced or (variation if sum(map(ord, identifier)) % 2 else control)
        return Assignment(variant, True, "flagsmith")

    def track(self, event, identifier, value=None):
        self.tracked.append((event, identifier, value))
        return True

    def close(self):
        pass


@pytest.fixture(scope="session")
def database():
    admin = create_engine("postgresql+psycopg://shopwise:shopwise@localhost:5434/shopwise", isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        if not c.execute(text("SELECT 1 FROM pg_database WHERE datname='shopwise_test'")).scalar():
            c.execute(text("CREATE DATABASE shopwise_test"))
    admin.dispose()
    dbmod.configure(TEST_URL)
    Base.metadata.drop_all(dbmod.engine())
    Base.metadata.create_all(dbmod.engine())
    from scripts.seed import seed_catalog, seed_demo
    s = dbmod.session()
    seed_catalog(s)
    seed_demo(s, reset=False)
    s.close()
    yield


@pytest.fixture
def exp():
    return FakeExperiment()


@pytest.fixture
def client(database, exp):
    from app.main import create_app
    app = create_app(Settings(database_url=TEST_URL, admin_token="admin-secret", gemini_api_key=""), exp)
    with TestClient(app) as c:
        yield c
