import asyncio

import pytest
from fastapi.testclient import TestClient

from backend import auth, tools, waiting
from backend.main import app
from backend.store import store


@pytest.fixture(autouse=True)
def fresh():
    store.reset()
    yield
    store.reset()


def ask_owner(lot=14, qty=42):
    """The clerk speaks a risky sale, then the session disappears (sign-out) while waiting."""
    async def scenario():
        st = tools.new_state()
        tools.check_rules(st, lot, "Garg Traders", 4000, qty)
        tools.check_buyer_credit(st)
        task = asyncio.create_task(tools.request_approval(st, lot))
        await asyncio.sleep(0.05)
        aid = list(store.approvals)[-1]
        task.cancel()
        return aid
    return asyncio.run(scenario())


def test_survives_sign_out_then_approve_and_confirm():
    aid = ask_owner()
    assert waiting.listing()[0]["status"] == "pending"
    with pytest.raises(waiting.WaitingError):
        waiting.confirm(aid)                      # not approved yet
    store.decide_approval(aid, "approve_advance")
    assert waiting.listing()[0]["status"] == "approved_advance"
    slip = waiting.confirm(aid)
    assert slip["gross"] == 168000 and slip["advance_due"] == 84840
    assert store.lots[14]["status"] == "sold" and len(store.messages) == 1 and not waiting.listing()
    with pytest.raises(waiting.WaitingError):
        waiting.confirm(aid)                      # only once


def test_undone_sale_does_not_come_back_as_waiting():
    aid = ask_owner()
    store.decide_approval(aid, "approve")
    waiting.confirm(aid)
    tools.undo_entry(tools.new_state(), 14)
    assert store.lots[14]["status"] == "unsold" and not waiting.listing()


def test_rejected_and_cancelled():
    aid = ask_owner()
    store.decide_approval(aid, "reject")
    with pytest.raises(waiting.WaitingError):
        waiting.confirm(aid)
    waiting.cancel(aid)
    assert not waiting.listing() and not store.slips


def test_repeated_request_replaces_the_old_card():
    first, second = ask_owner(), ask_owner()
    assert store.approvals[first]["status"] == "replaced"
    assert [r["id"] for r in waiting.listing()] == [second]


def test_buyer_account_changed_after_approval_is_refused():
    aid = ask_owner()
    store.decide_approval(aid, "approve")
    store.buyers["Garg Traders"]["outstanding"] += 50000
    with pytest.raises(waiting.WaitingError, match="changed"):
        waiting.confirm(aid)
    assert not store.slips and store.lots[14]["status"] == "unsold"


def test_http_clerk_can_confirm_farmer_cannot(monkeypatch):
    aid = ask_owner()
    store.decide_approval(aid, "approve")
    monkeypatch.setenv("FIREBASE_API_KEY", "x")
    monkeypatch.setenv("REVIEW_MUNIM_CODE", "m-1")
    monkeypatch.setenv("REVIEW_FARMER_CODE", "f-1")
    farmer, munim = TestClient(app, follow_redirects=False), TestClient(app, follow_redirects=False)
    farmer.post("/login", data={"passcode": "f-1"})
    assert farmer.get("/api/waiting").status_code == 403
    assert farmer.post(f"/api/waiting/{aid}/confirm").status_code == 403
    assert TestClient(app).post(f"/api/waiting/{aid}/confirm").status_code == 401
    munim.post("/login", data={"passcode": "m-1"})          # a new sign-in, as after logging out
    assert munim.get("/api/waiting").json()[0]["id"] == aid
    assert munim.post(f"/api/waiting/{aid}/confirm").status_code == 200
    assert munim.get("/api/waiting").json() == [] and auth.persona_for_code("m-1") == "munim"


def test_reset_releases_a_waiting_voice_session_at_once():
    async def scenario():
        st = tools.new_state()
        tools.check_rules(st, 14, "Garg Traders", 4000, 42)
        tools.check_buyer_credit(st)
        task = asyncio.create_task(tools.request_approval(st, 14))
        await asyncio.sleep(0.05)
        store.reset()
        result = await asyncio.wait_for(task, 2)          # not the 2 minute timeout
        assert result["decision"] == "cleared" and not tools.book_sale(st, 14, confirmed_by_clerk=True)["booked"]
        # and the next sale raises a new request that both screens can see
        st = tools.new_state()
        tools.check_rules(st, 14, "Garg Traders", 4000, 42)
        tools.check_buyer_credit(st)
        task = asyncio.create_task(tools.request_approval(st, 14))
        await asyncio.sleep(0.05)
        assert [r["status"] for r in waiting.listing()] == ["pending"]
        task.cancel()
    asyncio.run(scenario())
