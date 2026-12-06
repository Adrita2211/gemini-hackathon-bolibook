from fastapi.testclient import TestClient

from backend.main import app


def test_passcode_gate(monkeypatch):
    monkeypatch.setenv("APP_PASSCODE", "test-pass-123")
    c = TestClient(app, follow_redirects=False)
    assert c.get("/").status_code == 303
    assert c.get("/api/summary").status_code == 401
    assert c.post("/api/reset").status_code == 401
    assert c.post("/login", data={"passcode": "nope"}).status_code == 401
    ok = c.post("/login", data={"passcode": "test-pass-123"})
    assert ok.status_code == 303 and "HttpOnly" in ok.headers["set-cookie"]
    assert c.get("/api/summary").status_code == 200


def test_websocket_needs_sign_in(monkeypatch):
    import pytest
    from starlette.websockets import WebSocketDisconnect
    monkeypatch.setenv("APP_PASSCODE", "test-pass-123")
    with pytest.raises(WebSocketDisconnect):
        with TestClient(app).websocket_connect("/ws") as ws:
            ws.receive_text()


def test_deployed_without_passcode_is_locked(monkeypatch):
    monkeypatch.delenv("APP_PASSCODE", raising=False)
    monkeypatch.setenv("K_SERVICE", "bolibook")
    c = TestClient(app, follow_redirects=False)
    assert c.get("/api/summary").status_code == 401
    assert c.post("/login", data={"passcode": ""}).status_code == 401


def _firebase_env(monkeypatch):
    from backend import auth
    monkeypatch.setenv("FIREBASE_API_KEY", "fake-web-key")
    monkeypatch.setenv("OWNER_EMAILS", "owner@example.test")
    monkeypatch.setenv("CLERK_EMAILS", "clerk@example.test")
    monkeypatch.setattr(auth, "verify_firebase",
                        lambda tok: {"email": f"{tok}@example.test", "email_verified": True})


def test_firebase_roles(monkeypatch):
    _firebase_env(monkeypatch)
    owner, clerk, stranger = (TestClient(app, follow_redirects=False) for _ in range(3))
    assert "Sign in with Google" in owner.get("/login").text
    assert owner.post("/session", json={"idToken": "owner"}).status_code == 200
    assert clerk.post("/session", json={"idToken": "clerk"}).status_code == 200
    assert stranger.post("/session", json={"idToken": "stranger"}).status_code == 403
    assert owner.get("/api/summary").status_code == 200
    assert clerk.get("/").status_code == 200 and clerk.get("/api/messages").status_code == 403
    for path in ("/owner", "/api/summary", "/api/approvals", "/static/owner.html"):
        assert clerk.get(path).status_code == 403, path
    assert clerk.post("/api/approvals/A-001/approve").status_code == 403
    assert stranger.get("/api/summary").status_code == 401
    # removing access takes effect on the next request
    monkeypatch.setenv("CLERK_EMAILS", "")
    assert clerk.get("/api/today").status_code == 401


def test_forged_cookie_and_passcode_not_accepted_in_firebase_mode(monkeypatch):
    from backend import auth
    _firebase_env(monkeypatch)
    c = TestClient(app, follow_redirects=False)
    c.cookies.set(auth.COOKIE, auth.make_session("owner@example.test")[:-2] + "00")
    assert c.get("/api/summary").status_code == 401
    monkeypatch.setenv("APP_PASSCODE", "test-pass-123")
    assert c.post("/login", data={"passcode": "test-pass-123"}).status_code == 401  # APP_PASSCODE is not a Firebase login
    assert c.get("/api/summary").status_code == 401
