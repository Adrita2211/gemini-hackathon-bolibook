"""HTTP endpoints and websocket error path, with the outside services replaced by stand-ins."""
import pytest
from fastapi.testclient import TestClient

from backend import main, owner_agent, settings_source
from backend.store import store


@pytest.fixture()
def client(monkeypatch):
    async def no_refresh(*a, **k):
        return {"source": "defaults", "version": None, "error": None}

    monkeypatch.setattr(settings_source, "refresh", no_refresh)
    monkeypatch.delenv("K_SERVICE", raising=False)
    store.reset()
    with TestClient(main.app) as c:
        yield c
    store.reset()


def test_health_and_read_only_lists(client):
    body = client.get("/api/health").json()
    assert body["ok"] and body["data"] == "memory" and body["engine"] == "direct"
    assert isinstance(client.get("/api/approvals").json(), list)
    assert isinstance(client.get("/api/slips").json(), list)
    assert isinstance(client.get("/api/audit").json(), list)
    assert isinstance(client.get("/api/today").json(), list)
    assert isinstance(client.get("/api/waiting").json(), (list, dict))
    assert "lots" in client.get("/api/summary").json() or client.get("/api/summary").status_code == 200
    assert client.get("/api/messages").json() == []
    assert client.get("/api/disputes").json() == []


def test_unknown_ids_are_404_and_bad_decisions_400(client):
    assert client.post("/api/approvals/nope/approve").status_code == 404
    assert client.post("/api/approvals/nope/maybe").status_code == 400
    assert client.post("/api/messages/nope/reply", json={"text": "x"}).status_code == 404
    assert client.post("/api/disputes/nope/accept", json={}).status_code == 404
    assert client.post("/api/waiting/nope/confirm").status_code == 409
    assert client.post("/api/waiting/nope/explode").status_code == 400


def test_owner_ask_validates_and_hides_errors(client, monkeypatch):
    assert client.post("/api/owner/ask", json={"question": "  "}).status_code == 400
    monkeypatch.setattr(owner_agent, "ask", lambda q, user: f"answer to {q}")
    assert client.post("/api/owner/ask", json={"question": "who is overdue?"}).json() == {
        "answer": "answer to who is overdue?"}

    def boom(q, user):
        raise RuntimeError("secret internals")
    monkeypatch.setattr(owner_agent, "ask", boom)
    r = client.post("/api/owner/ask", json={"question": "x"})
    assert r.status_code == 502 and "secret" not in r.text


def test_rules_save_errors_map_to_http_codes(client, monkeypatch):
    async def bad_value(body):
        raise ValueError("out of range")

    async def broken(body):
        raise RuntimeError("store down")

    async def fine(body):
        return {"version": 7}
    monkeypatch.setattr(settings_source, "save", bad_value)
    assert client.post("/api/rules", json={"x": 1}).status_code == 409
    monkeypatch.setattr(settings_source, "save", broken)
    assert client.post("/api/rules", json={"x": 1}).status_code == 502
    monkeypatch.setattr(settings_source, "save", fine)
    assert client.post("/api/rules", json={"x": 1}).json() == {"version": 7}
    assert any(e["kind"] == "rules_changed" for e in store.audit)
    assert isinstance(client.get("/api/rules").json(), dict)


def test_simulated_approval_then_decision_then_reset(client):
    assert client.post("/api/dev/simulate-approval").json() == {"ok": True}
    pending = [a for a in client.get("/api/approvals").json() if a["status"] == "pending"]
    assert pending
    done = client.post(f"/api/approvals/{pending[0]['id']}/approve").json()
    assert done["status"] == "approved"
    assert client.post("/api/reset").json() == {"ok": True}
    assert client.get("/api/approvals").json() == []


def test_simulated_approval_is_not_available_when_deployed(monkeypatch):
    import asyncio

    from fastapi import HTTPException
    monkeypatch.setenv("K_SERVICE", "bolibook")
    with pytest.raises(HTTPException) as err:
        asyncio.run(main.simulate_approval())
    assert err.value.status_code == 404


def test_pages_and_logout(client):
    for path in ("/", "/owner", "/farmer"):
        r = client.get(path)
        assert r.status_code == 200 and "<html" in r.text.lower()
    assert client.get("/logout", follow_redirects=False).status_code in (302, 307)
    assert client.get("/static/style.css").status_code == 200


def test_websocket_surfaces_a_failing_voice_engine(client, monkeypatch):
    from backend import agent

    class Broken:
        def __init__(self, ws):
            pass

        async def run(self):
            raise RuntimeError("model unavailable")
    monkeypatch.setattr(agent, "LiveBridge", Broken)
    with client.websocket_connect("/ws") as ws:
        msg = ws.receive_json()
    assert msg["type"] == "error" and "model unavailable" in msg["message"]
