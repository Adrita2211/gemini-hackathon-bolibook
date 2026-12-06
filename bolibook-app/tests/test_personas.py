import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend import auth, seed, tools
from backend.main import app
from backend.store import store

CODES = {"munim": "munim-code-1", "arhtiya": "arhtiya-code-2", "farmer": "farmer-code-3"}


@pytest.fixture(autouse=True)
def personas(monkeypatch):
    monkeypatch.setenv("FIREBASE_API_KEY", "x")
    for name, code in CODES.items():
        monkeypatch.setenv(f"REVIEW_{name.upper()}_CODE", code)
    store.reset()
    for lot, buyer in ((14, "Singh Brothers"), (4, "Sharma Grain Co")):   # Gurpreet's and Manpreet's lots
        st = tools.new_state()
        tools.check_rules(st, lot, buyer, 4000, seed.LOTS[lot]["declared_qty"])
        tools.check_buyer_credit(st)
        tools.book_sale(st, lot, confirmed_by_clerk=True)
        tools.notify_farmer(st)
    yield
    store.reset()


def login(persona):
    c = TestClient(app, follow_redirects=False)
    r = c.post("/login", data={"passcode": CODES[persona]})
    assert r.status_code == 303, persona
    return c


def test_login_page_and_wrong_code():
    c = TestClient(app, follow_redirects=False)
    page = c.get("/login").text
    assert "Sign in with Google" in page and "Reviewer passcode" in page
    assert not any(code in page for code in CODES.values())
    assert c.post("/login", data={"passcode": "nope"}).status_code == 401
    assert c.get("/api/today").status_code == 401


def test_munim_records_but_cannot_see_owner_things():
    c = login("munim")
    assert c.get("/").status_code == 200 and c.get("/api/today").status_code == 200
    for path in ("/owner", "/api/approvals", "/api/summary", "/api/rules", "/api/disputes"):
        assert c.get(path).status_code == 403, path
    assert c.post("/api/reset").status_code == 403


def test_arhtiya_reviewer_works_but_cannot_change_rules_or_reset():
    c = login("arhtiya")
    for path in ("/", "/owner", "/api/summary", "/api/approvals", "/api/disputes", "/api/rules", "/api/today"):
        assert c.get(path).status_code == 200, path
    assert c.post("/api/rules", json={"commission_pct": 0}).status_code == 403
    assert c.post("/api/reset").status_code == 403
    assert c.post("/api/dev/simulate-approval").status_code == 403
    assert len(store.slips) == 2 and seed.RULES["commission_pct"] == 2.5


def test_farmer_sees_and_answers_only_own_messages():
    c = login("farmer")
    assert c.get("/").headers["location"] == "/farmer" and c.get("/farmer").status_code == 200
    mine = c.get("/api/messages").json()
    assert mine and all(m["to"] == "Gurpreet Singh" for m in mine)
    other = next(m for m in store.messages if m["to"] != "Gurpreet Singh")
    assert c.post(f"/api/messages/{other['id']}/reply", json={"text": "galat"}).status_code == 404
    assert c.post(f"/api/messages/{mine[0]['id']}/reply", json={"text": "haan"}).status_code == 200
    for path in ("/owner", "/api/today", "/api/summary", "/api/slips", "/api/disputes", "/api/rules", "/static/app.js"):
        assert c.get(path).status_code == 403, path
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/ws") as ws:
            ws.receive_text()


def test_changing_or_clearing_a_code_ends_the_session(monkeypatch):
    c = login("munim")
    monkeypatch.setenv("REVIEW_MUNIM_CODE", "a-new-code")
    assert c.get("/api/today").status_code == 401
    monkeypatch.setenv("REVIEW_MUNIM_CODE", "")
    assert TestClient(app).post("/login", data={"passcode": ""}).status_code in (401, 422)
    assert auth.persona_for_code("") is None


def test_sign_out_button_ends_the_session_for_every_persona():
    for persona, page in (("munim", "/"), ("arhtiya", "/owner"), ("farmer", "/farmer")):
        c = login(persona)
        assert 'href="/logout">Sign out</a>' in c.get(page).text, persona
        r = c.get("/logout")
        assert r.status_code == 303 and r.headers["location"] == "/login", persona
        assert c.get(page).status_code in (303, 401), persona


def test_only_the_farmer_can_answer_and_each_persona_gets_its_pages():
    msg = next(m for m in store.messages if m["to"] == "Gurpreet Singh")
    munim, arhtiya, farmer = login("munim"), login("arhtiya"), login("farmer")
    assert munim.get("/farmer").status_code == 403 and munim.get("/api/messages").status_code == 403
    assert arhtiya.get("/farmer").status_code == 200 and arhtiya.get("/api/messages").json()
    for c in (munim, arhtiya):
        assert c.post(f"/api/messages/{msg['id']}/reply", json={"text": "haan"}).status_code == 403
    assert msg["reply"] is None
    assert [c.get("/api/me").json() for c in (munim, arhtiya, farmer)] == [
        {"persona": "munim", "can_reply": False}, {"persona": "arhtiya", "can_reply": False},
        {"persona": "farmer", "can_reply": True}]
    assert farmer.get("/static/menu.js").status_code == 200
    assert farmer.post(f"/api/messages/{msg['id']}/reply", json={"text": "haan"}).status_code == 200
