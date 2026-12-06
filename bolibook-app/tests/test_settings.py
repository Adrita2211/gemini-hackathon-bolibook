import asyncio
import copy

import pytest

from backend import disputes, seed, settings_source, tools
from backend.store import store

# The rule values the deployed data store starts with
RECORD = {
    "version": 1, "commission_pct": 2.5, "market_fee_pct": 1.0, "labour_per_quintal": 2.0, "advance_pct": 50,
    "qty_tolerance_pct": 5, "qty_short_pct": 10, "overdue_days_limit": 30, "rate_band_low": 0.6,
    "rate_band_high": 1.6, "msp_wheat": 2425, "msp_paddy_common": 2369, "msp_maize": 2400,
}


@pytest.fixture(autouse=True)
def restore_rules():
    rules, crops = copy.deepcopy(seed.RULES), copy.deepcopy(seed.CROPS)
    settings_source.STATUS.update(source="built-in", version=None, error=None, checked=0.0)
    yield
    seed.RULES.clear()
    seed.RULES.update(rules)
    seed.CROPS.clear()
    seed.CROPS.update(crops)
    store.reset()


def book():
    store.reset()
    st = tools.new_state()
    tools.check_rules(st, 14, "Singh Brothers", 4000, 42)
    tools.check_buyer_credit(st)
    slip = tools.book_sale(st, 14, confirmed_by_clerk=True)["slip"]
    tools.update_ledger(st)
    tools.notify_farmer(st)
    return slip


def use(monkeypatch, record):
    monkeypatch.setenv("RULES_DATA_STORE", "test-store")
    monkeypatch.setattr(settings_source, "fetch", lambda _store: record)
    return asyncio.run(settings_source.refresh(force=True))


def test_shipped_record_matches_the_built_in_rules():
    values = settings_source.validate(RECORD)
    before = copy.deepcopy(seed.RULES)
    settings_source.apply(values)
    assert before == seed.RULES


def test_changed_commission_applies_to_the_next_sale_only(monkeypatch):
    old = book()
    assert old["commission"] == 4200
    assert use(monkeypatch, {**RECORD, "commission_pct": 3, "version": 2})["source"] == "data store"
    assert book()["commission"] == 5040


def test_correction_keeps_the_terms_of_the_original_sale(monkeypatch):
    book()
    use(monkeypatch, {**RECORD, "commission_pct": 3})
    disputes.farmer_reply(store.messages[0]["id"], "galat", "rate")
    disputes.resolve("D-001", "correct", rate=4100)
    assert store.slips["S-0001"]["commission"] == round(4100 * 42 * 0.025, 2)


def test_bad_or_unreadable_record_keeps_last_good_rules(monkeypatch):
    for bad in ({**RECORD, "commission_pct": 25}, {k: v for k, v in RECORD.items() if k != "advance_pct"},
                {**RECORD, "market_fee_pct": "abc"}):
        status = use(monkeypatch, bad)
        assert status["error"] and seed.RULES["commission_pct"] == 2.5

    def boom(_store):
        raise RuntimeError("no access")
    monkeypatch.setattr(settings_source, "fetch", boom)
    assert "no access" in asyncio.run(settings_source.refresh(force=True))["error"]


def test_owner_save_applies_at_once_and_bad_values_write_nothing(monkeypatch):
    stored, writes = dict(RECORD), []
    monkeypatch.setenv("RULES_DATA_STORE", "test-store")
    monkeypatch.setattr(settings_source, "fetch", lambda _s: dict(stored))
    monkeypatch.setattr(settings_source, "write", lambda _s, v: (writes.append(v), stored.update(v)))
    result = asyncio.run(settings_source.save({"commission_pct": 3}))
    assert result["values"]["commission_pct"] == 3 and result["version"] == RECORD["version"] + 1
    assert book()["commission"] == 5040
    for bad in ({"commission_pct": 25}, {"commission_pct": "abc"}, {"commission_pct": None}, {"msp_wheat": 1}, {}):
        with pytest.raises(ValueError):
            asyncio.run(settings_source.save(bad))
    assert len(writes) == 1 and seed.RULES["commission_pct"] == 3


def test_only_the_owner_can_see_or_change_rules(monkeypatch):
    from fastapi.testclient import TestClient

    from backend import auth
    from backend.main import app
    monkeypatch.setenv("FIREBASE_API_KEY", "x")
    monkeypatch.setenv("CLERK_EMAILS", "c@example.test")
    c = TestClient(app, follow_redirects=False)
    assert c.post("/api/rules", json={"commission_pct": 0}).status_code == 401
    c.cookies.set(auth.COOKIE, auth.make_session("c@example.test"))
    assert c.get("/api/rules").status_code == 403
    assert c.post("/api/rules", json={"commission_pct": 0}).status_code == 403
    assert seed.RULES["commission_pct"] == 2.5
