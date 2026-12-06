import pytest
from fastapi.testclient import TestClient

from backend import disputes, tools
from backend.main import app
from backend.store import store


def book(lot=14, buyer="Singh Brothers", rate=4000, qty=42):
    store.reset()
    st = tools.new_state()
    tools.check_rules(st, lot, buyer, rate, qty)
    tools.check_buyer_credit(st)
    tools.book_sale(st, lot, confirmed_by_clerk=True)
    tools.update_ledger(st)
    tools.notify_farmer(st)
    return store.slips["S-0001"], store.messages[0]


def test_haan_confirms_and_only_one_reply_counts():
    slip, msg = book()
    disputes.farmer_reply(msg["id"], "haan")
    assert slip["farmer_status"] == "confirmed" and not store.disputes
    with pytest.raises(disputes.DisputeError):
        disputes.farmer_reply(msg["id"], "galat")


def test_galat_then_correct_rewrites_slip_ledger_and_messages_farmer():
    slip, msg = book()
    disputes.farmer_reply(msg["id"], "galat", "rate")
    assert store.summary()["open_disputes"] == 1 and slip["farmer_status"] == "disputed"
    d = disputes.resolve("D-001", "correct", rate="4100")
    assert d["status"] == "corrected" and slip["gross"] == 172200
    assert slip["commission"] == 4305 and slip["buyer_receivable"] == 173922
    assert store.buyers["Singh Brothers"]["outstanding"] == 100000 + 173922
    assert store.farmer_payable["Gurpreet Singh"] == slip["farmer_payable"]
    assert len(store.messages) == 2 and store.messages[1]["reply"] is None
    disputes.farmer_reply(store.messages[1]["id"], "haan")   # farmer confirms the correction
    assert slip["farmer_status"] == "confirmed"
    with pytest.raises(disputes.DisputeError):
        disputes.resolve("D-001", "reverse")


def test_reverse_restores_ledger_and_frees_lot():
    _slip, msg = book()
    disputes.farmer_reply(msg["id"], "galat", "quantity")
    disputes.resolve("D-001", "reverse")
    assert not store.slips and store.lots[14]["status"] == "unsold"
    assert store.buyers["Singh Brothers"]["outstanding"] == 100000
    assert store.farmer_payable["Gurpreet Singh"] == 0
    assert store.summary()["commission_today"] == 0


def test_bad_corrections_are_refused_and_change_nothing():
    slip, msg = book()
    disputes.farmer_reply(msg["id"], "galat", "rate")
    for kwargs in ({"rate": "400"}, {"qty": "90"}, {"qty": "-1"}, {}):
        with pytest.raises(disputes.DisputeError):
            disputes.resolve("D-001", "correct", **kwargs)
    with pytest.raises(ValueError):
        disputes.resolve("D-001", "correct", rate="abc")
    assert slip["gross"] == 168000 and store.disputes["D-001"]["status"] == "open"


def test_http_flow_and_clerk_cannot_settle(monkeypatch):
    from backend import auth
    _slip, msg = book()
    monkeypatch.setenv("FIREBASE_API_KEY", "x")
    monkeypatch.setenv("CLERK_EMAILS", "c@example.test")
    monkeypatch.setenv("OWNER_EMAILS", "o@example.test")
    c = TestClient(app, follow_redirects=False)
    c.cookies.set(auth.COOKIE, auth.make_session("c@example.test"))
    assert c.post(f"/api/messages/{msg['id']}/reply", json={"text": "galat", "reason": "rate"}).status_code == 403
    disputes.farmer_reply(msg["id"], "galat", "rate")   # the farmer's own reply
    assert c.get("/api/disputes").status_code == 403
    assert c.post("/api/disputes/D-001/reverse", json={}).status_code == 403
    o = TestClient(app, follow_redirects=False)
    o.cookies.set(auth.COOKIE, auth.make_session("o@example.test"))
    assert o.get("/api/disputes").json()[0]["status"] == "open"
    assert o.post("/api/disputes/D-001/correct", json={"rate": "abc"}).status_code == 409
    assert o.post("/api/disputes/D-001/keep", json={}).json()["status"] == "kept"
    store.reset()


def test_today_list_is_open_to_clerks_without_commission(monkeypatch):
    from backend import auth
    book()
    monkeypatch.setenv("FIREBASE_API_KEY", "x")
    monkeypatch.setenv("CLERK_EMAILS", "c@example.test")
    c = TestClient(app, follow_redirects=False)
    assert c.get("/api/today").status_code == 401
    c.cookies.set(auth.COOKIE, auth.make_session("c@example.test"))
    rows = c.get("/api/today").json()
    assert rows[0]["lot"] == 14 and rows[0]["amount"] == 168000 and "commission" not in rows[0]
    store.reset()
