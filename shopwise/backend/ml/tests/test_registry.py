import pytest

from ml.registry import BASELINE, Registry, RegistryError


def _reg(tmp_path):
    return Registry(tmp_path / "registry.json")


def _evaluated(r, version="v1", sources=("quick_commerce_screen_recordings",)):
    m = r.register(task="screen-activity", name="ml", version=version, kind="torch", data_sources=list(sources),
                   artifact="x.pt", classes=["A"])
    r.record_evaluation(m["id"], "report.json", {"macro_f1": 0.8})
    return m


def test_baseline_is_production_fallback(tmp_path):
    r = _reg(tmp_path)
    assert r.production("screen-activity")["id"] == BASELINE["id"]
    with pytest.raises(RegistryError):
        r.archive(BASELINE["id"], "me", "no")


def test_non_commercial_model_can_be_staged_but_never_promoted(tmp_path):
    r = _reg(tmp_path)
    m = _evaluated(r, sources=("klarna_product_page_dataset_WTL_50k",))
    assert m["commercial_use"] is False
    r.to_staging(m["id"], "me")
    with pytest.raises(RegistryError, match="non-commercial"):
        r.promote(m["id"], approved_by="admin", reason="better")


def test_promotion_needs_order_and_approver_and_rollback_restores(tmp_path):
    r = _reg(tmp_path)
    m = _evaluated(r)
    with pytest.raises(RegistryError):
        r.promote(m["id"], approved_by="admin", reason="x")             # not staged
    r.to_staging(m["id"], "me")
    with pytest.raises(RegistryError):
        r.promote(m["id"], approved_by="", reason="x")                  # no approver
    r.promote(m["id"], approved_by="admin", reason="won A/B")
    assert r.production("screen-activity")["id"] == m["id"]
    assert r.get(BASELINE["id"])["status"] == "STAGING"
    r.rollback("screen-activity", by="admin", reason="regression")
    assert r.production("screen-activity")["id"] == BASELINE["id"]
    r.save()
    assert Registry(tmp_path / "registry.json").production("screen-activity")["id"] == BASELINE["id"]


def test_cannot_register_same_version_twice_or_skip_evaluation(tmp_path):
    r = _reg(tmp_path)
    m = r.register(task="t", name="n", version="v1", kind="k", data_sources=[], artifact="a", classes=[])
    with pytest.raises(RegistryError):
        r.register(task="t", name="n", version="v1", kind="k", data_sources=[], artifact="a", classes=[])
    with pytest.raises(RegistryError):
        r.to_staging(m["id"], "me")
