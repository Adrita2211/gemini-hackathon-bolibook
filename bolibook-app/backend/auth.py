"""Sign-in gate in front of the whole app: pages, APIs and the voice WebSocket.

Two modes:
  firebase  FIREBASE_API_KEY set. Google sign-in in the browser, the ID token is verified here,
            and the email must be listed in OWNER_EMAILS or CLERK_EMAILS (roles).
  passcode  APP_PASSCODE set. One shared code with full access (fallback).
With neither: open when run locally, locked when deployed (K_SERVICE set).

Reviewer passcodes (optional, any mode with sign-in): REVIEW_MUNIM_CODE, REVIEW_ARHTIYA_CODE and
REVIEW_FARMER_CODE each open one persona. Clearing a code ends its sessions at once.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from http.cookies import SimpleCookie
from urllib.parse import parse_qs

COOKIE = "bolibook_session"
SESSION_SECONDS = 12 * 3600
_FALLBACK_SECRET = secrets.token_hex(32)

# Anything starting with one of these needs the owner role.
OWNER_ONLY = ("/owner", "/static/owner.html", "/api/approvals", "/api/summary", "/api/slips",
              "/api/audit", "/api/reset", "/api/dev", "/api/owner", "/api/disputes", "/api/rules")

# persona -> (setting holding its passcode, role it gets)
PERSONAS = {"munim": ("REVIEW_MUNIM_CODE", "clerk"), "arhtiya": ("REVIEW_ARHTIYA_CODE", "reviewer"),
            "farmer": ("REVIEW_FARMER_CODE", "farmer")}
# the arhtiya reviewer works as the owner, but cannot change rules or wipe the data
REVIEWER_BLOCKED = ("/api/reset", "/api/dev", "/api/audit")
# the farmer inbox stands in for the farmer's phone, so the clerk does not get it
CLERK_BLOCKED = ("/farmer", "/static/farmer.html", "/api/messages")
# the farmer sees only their own messages
FARMER_ALLOWED = ("/farmer", "/static/style.css", "/static/menu.js", "/api/messages")

CODE_FORM = """<form method="post" action="/login"><input type="password" name="passcode" placeholder="Reviewer passcode" required>
<button>Enter</button></form>"""

STYLE = """<style>body{font-family:system-ui,Arial,sans-serif;background:#0a1226;color:#fff;display:grid;place-items:center;
min-height:100vh;margin:0}main{background:#fff;color:#222;padding:24px;border-radius:14px;width:min(320px,90vw)}
input,button{width:100%;box-sizing:border-box;padding:12px;margin-top:10px;border-radius:8px;border:1px solid #ccc;font-size:16px}
button{background:#1e7a3a;color:#fff;border:0;font-weight:700;cursor:pointer}p{color:#c62828;margin:8px 0 0;font-size:14px}</style>"""
HEAD = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1"><title>BoliBook - Sign in</title>'
        + STYLE + "</head><body><main><b>BoliBook</b>")

FIREBASE_PAGE = HEAD + """
<button id="g">Sign in with Google</button><p id="m"></p>__CODE__</main>
<script type="module">
import { initializeApp } from "https://www.gstatic.com/firebasejs/10.12.2/firebase-app.js";
import { getAuth, GoogleAuthProvider, signInWithPopup } from "https://www.gstatic.com/firebasejs/10.12.2/firebase-auth.js";
const auth = getAuth(initializeApp(__CONFIG__));
const m = document.getElementById("m");
document.getElementById("g").onclick = async () => {
  m.textContent = "";
  try {
    const provider = new GoogleAuthProvider();
    provider.setCustomParameters({ prompt: "select_account" });
    const cred = await signInWithPopup(auth, provider);
    const r = await fetch("/session", { method: "POST", headers: { "Content-Type": "application/json" },
                                        body: JSON.stringify({ idToken: await cred.user.getIdToken() }) });
    if (!r.ok) { m.textContent = (await r.json()).detail; return; }
    location.href = "/";
  } catch (e) { m.textContent = e.message; }
};
</script></body></html>"""

PASSCODE_PAGE = HEAD + """<form method="post" action="/login">
<input type="password" name="passcode" placeholder="Passcode" required autofocus><button>Enter</button></form>__MSG__</main></body></html>"""


def _env(name, default=""):
    return os.getenv(name, default).strip()


def mode():
    if _env("FIREBASE_API_KEY"):
        return "firebase"
    if _env("APP_PASSCODE"):
        return "passcode"
    return "locked" if os.getenv("K_SERVICE") else "open"


def role_for(email):
    email = (email or "").strip().lower()

    def listed(name):
        return [e.strip().lower() for e in _env(name).split(",") if e.strip()]

    if email and email in listed("OWNER_EMAILS"):
        return "owner"
    if email and email in listed("CLERK_EMAILS"):
        return "clerk"
    return None


def _fingerprint(code):
    return hashlib.sha256(code.encode()).hexdigest()[:12]


def persona_for_code(given):
    """The persona whose passcode this is, or None."""
    found = None
    for name, (setting, _role) in PERSONAS.items():
        code = _env(setting)
        if code and hmac.compare_digest(given.encode(), code.encode()):
            found = name
    return found


def persona_role(who):
    """Role for a reviewer session "review:<persona>:<fingerprint>", None once the passcode changes."""
    parts = (who or "").split(":")
    if len(parts) != 3 or parts[0] != "review" or parts[1] not in PERSONAS:
        return None
    setting, role = PERSONAS[parts[1]]
    return role if _env(setting) and parts[2] == _fingerprint(_env(setting)) else None


def _secret():
    return (_env("SESSION_SECRET") or _env("APP_PASSCODE") or _FALLBACK_SECRET).encode()


def make_session(who):
    body = base64.urlsafe_b64encode(json.dumps({"who": who, "exp": int(time.time()) + SESSION_SECONDS}).encode()).decode()
    return body + "." + hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()


def read_session(value):
    """The signed-in identity, or None if the cookie is missing, forged or expired."""
    body, _, sig = (value or "").partition(".")
    if not sig or not hmac.compare_digest(sig.encode(), hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest().encode()):
        return None
    data = json.loads(base64.urlsafe_b64decode(body.encode()))
    return data["who"] if data["exp"] > time.time() else None


def verify_firebase(id_token_str):
    """Verifies a Firebase ID token and returns its claims. Raises if it is not valid for this project."""
    from google.auth.transport import requests
    from google.oauth2 import id_token
    project = _env("FIREBASE_PROJECT_ID") or _env("GOOGLE_CLOUD_PROJECT", "bolibook")
    claims = id_token.verify_firebase_token(id_token_str, requests.Request(), audience=project)
    if not claims or claims.get("iss") != f"https://securetoken.google.com/{project}":
        raise ValueError("token is not for this project")
    return claims


class PasscodeGate:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket") or mode() == "open":
            return await self.app(scope, receive, send)

        current, path = mode(), scope["path"]
        headers = {k.decode().lower(): v.decode("latin-1") for k, v in scope["headers"]}

        if scope["type"] == "http":
            if path == "/login":
                return await self._login(scope, receive, send, current)
            if path == "/session" and scope["method"] == "POST" and current == "firebase":
                return await self._session(receive, send)
            if path == "/logout":
                return await self._reply(send, 303, "", "text/plain", [(b"location", b"/login"), self._cookie("", 0)])

        cookie = SimpleCookie(headers.get("cookie", ""))
        who = read_session(cookie[COOKIE].value) if COOKIE in cookie and current != "locked" else None
        role = None
        if who:
            # roles are looked up on every request, so removing an email or passcode takes effect at once
            role = persona_role(who) or ("owner" if current == "passcode" and who == "passcode" else (
                role_for(who) if current == "firebase" else None))

        denied = None
        method = scope.get("method", "GET")
        if not role:
            denied = 401
        elif role == "reviewer":
            if path.startswith(REVIEWER_BLOCKED) or (path.startswith("/api/rules") and method != "GET"):
                denied = 403
        elif role == "farmer":
            if scope["type"] == "websocket" or not path.startswith(FARMER_ALLOWED):
                if path == "/":
                    return await self._reply(send, 303, "", "text/plain", [(b"location", b"/farmer")])
                denied = 403
        elif role != "owner" and path.startswith(OWNER_ONLY + CLERK_BLOCKED):
            denied = 403
        # answering haan / galat is the farmer's act (an owner signed in with Google may, to run a demo)
        can_reply = role in ("farmer", "owner")
        if not denied and path.startswith("/api/messages/") and not can_reply:
            denied = 403
        if role and path == "/api/me":
            persona = {"clerk": "munim", "reviewer": "arhtiya"}.get(role, role)
            return await self._reply(send, 200, json.dumps({"persona": persona, "can_reply": can_reply}),
                                     "application/json")
        if not denied:
            if role == "farmer":
                scope["bolibook_farmer"] = _env("REVIEW_FARMER_NAME", "Gurpreet Singh")
            # inside the app a reviewer behaves as the owner; the limits above are applied here
            scope["bolibook_role"], scope["bolibook_user"] = "owner" if role == "reviewer" else role, who
            return await self.app(scope, receive, send)

        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
        elif path.startswith("/api/"):
            await self._reply(send, denied, json.dumps({"detail": "sign in required" if denied == 401 else "not available for this login"}),
                              "application/json")
        elif denied == 403:
            await self._reply(send, 403, HEAD + '<p>This page is not available for your login.</p><a href="/">Back</a> '
                              '| <a href="/logout">Sign out</a></main></body></html>', "text/html")
        else:
            await self._reply(send, 303, "", "text/plain", [(b"location", b"/login")])

    def _cookie(self, value, max_age):
        flags = f"; HttpOnly; SameSite=Strict; Path=/; Max-Age={max_age}" + ("; Secure" if os.getenv("K_SERVICE") else "")
        return (b"set-cookie", f"{COOKIE}={value}{flags}".encode())

    async def _body(self, receive):
        body = b""
        while True:
            msg = await receive()
            body += msg.get("body", b"")
            if not msg.get("more_body") or len(body) > 8192:
                return body

    async def _session(self, receive, send):
        try:
            token = json.loads(await self._body(receive))["idToken"]
            claims = await asyncio.to_thread(verify_firebase, token)
        except Exception as e:
            print("sign-in rejected:", type(e).__name__, str(e)[:200])
            return await self._reply(send, 401, '{"detail":"Sign-in could not be verified"}', "application/json")
        email = claims.get("email", "")
        if not claims.get("email_verified") or not role_for(email):
            return await self._reply(send, 403, '{"detail":"This account has not been given access"}', "application/json")
        await self._reply(send, 200, '{"ok":true}', "application/json",
                          [self._cookie(make_session(email), SESSION_SECONDS)])

    async def _login(self, scope, receive, send, current):
        reviewers = any(_env(setting) for setting, _role in PERSONAS.values())
        if scope["method"] == "POST" and current != "locked":
            given = parse_qs((await self._body(receive)).decode("utf-8", "ignore")).get("passcode", [""])[0]
            persona = persona_for_code(given) if given else None
            if persona:
                who = f"review:{persona}:{_fingerprint(given)}"
                print("reviewer sign-in:", persona)
                start = b"/farmer" if persona == "farmer" else b"/"
                return await self._reply(send, 303, "", "text/plain",
                                         [(b"location", start), self._cookie(make_session(who), SESSION_SECONDS)])
            if current == "passcode" and hmac.compare_digest(given.encode(), _env("APP_PASSCODE").encode()):
                return await self._reply(send, 303, "", "text/plain",
                                         [(b"location", b"/"), self._cookie(make_session("passcode"), SESSION_SECONDS)])
            await asyncio.sleep(1.5)  # slows down guessing
            return await self._reply(send, 401, HEAD + CODE_FORM + '<p>Wrong passcode</p></main></body></html>', "text/html")
        if current == "firebase":
            project = _env("FIREBASE_PROJECT_ID") or _env("GOOGLE_CLOUD_PROJECT", "bolibook")
            config = {"apiKey": _env("FIREBASE_API_KEY"), "projectId": project,
                      "authDomain": _env("FIREBASE_AUTH_DOMAIN") or f"{project}.firebaseapp.com"}
            page = FIREBASE_PAGE.replace("__CONFIG__", json.dumps(config).replace("<", "\\u003c"))
            page = page.replace("__CODE__", CODE_FORM if reviewers else "")
            return await self._reply(send, 200, page, "text/html")
        if current == "locked":
            return await self._reply(send, 401, PASSCODE_PAGE.replace("__MSG__", "<p>Sign-in is not configured.</p>"),
                                     "text/html")
        await self._reply(send, 200, PASSCODE_PAGE.replace("__MSG__", ""), "text/html")

    async def _reply(self, send, status, text, ctype, extra=()):
        data = text.encode()
        await send({"type": "http.response.start", "status": status, "headers": [
            (b"content-type", f"{ctype}; charset=utf-8".encode()),
            (b"content-length", str(len(data)).encode()), (b"cache-control", b"no-store"), *extra]})
        await send({"type": "http.response.body", "body": data})
