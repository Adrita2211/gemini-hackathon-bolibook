import contextlib
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from . import disputes  # noqa: E402
from .auth import PasscodeGate  # noqa: E402
from .store import store  # noqa: E402

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(_app):
    if os.getenv("DATA_BACKEND", "memory").strip().lower() == "firestore":
        from .persist import FirestoreMirror
        mirror = FirestoreMirror(project=os.getenv("GOOGLE_CLOUD_PROJECT", "bolibook"))
        loaded = mirror.load(store)
        store.mirror = mirror
        await store.save()   # seeds an empty database; otherwise only fixes expired approvals
        print("Firestore:", "loaded existing data" if loaded else "seeded demo data")
    from . import settings_source
    status = await settings_source.refresh(force=True)
    print("Rules:", status["source"], status["version"] or "", status["error"] or "")
    yield


_background = set()
app = FastAPI(title="BoliBook", lifespan=lifespan)
app.add_middleware(PasscodeGate)


@app.get("/api/health")
async def health():
    from . import settings_source
    await settings_source.refresh()
    mode = "api-key" if os.getenv("GEMINI_API_KEY", "").strip() else "vertex"
    return {"ok": True, "auth": mode, "model": os.getenv("LIVE_MODEL", "gemini-3.8-live"),
            "project": os.getenv("GOOGLE_CLOUD_PROJECT", "bolibook"),
            "engine": os.getenv("VOICE_ENGINE", "direct"), "data": "firestore" if store.mirror else "memory",
            "save_error": store.last_save_error,
            "rules": {k: v for k, v in settings_source.STATUS.items() if k != "checked"}}


@app.get("/api/approvals")
def approvals():
    return sorted(store.approvals.values(), key=lambda a: a["created"], reverse=True)


@app.post("/api/approvals/{aid}/{decision}")
async def decide(aid: str, decision: str):
    if decision not in ("approve", "approve_advance", "reject"):
        raise HTTPException(400, "decision must be approve, approve_advance or reject")
    try:
        rec = store.decide_approval(aid, decision)
    except KeyError:
        raise HTTPException(404, "unknown approval") from None
    await store.save()
    return rec


@app.get("/api/messages")
def messages(request: Request):
    farmer = request.scope.get("bolibook_farmer")   # set for the farmer login: own messages only
    return [m for m in reversed(store.messages) if not farmer or m["to"] == farmer]


@app.post("/api/messages/{mid}/reply")
async def reply(mid: str, body: dict, request: Request):
    farmer = request.scope.get("bolibook_farmer")
    if farmer and not any(x["id"] == mid and x["to"] == farmer for x in store.messages):
        raise HTTPException(404, "unknown message")
    try:
        msg = disputes.farmer_reply(mid, str(body.get("text", "")), str(body.get("reason", "other")))
    except KeyError:
        raise HTTPException(404, "unknown message") from None
    except disputes.DisputeError as e:
        raise HTTPException(409, str(e)) from None
    await store.save()
    return msg


@app.get("/api/disputes")
def list_disputes():
    """Owner-only (see auth.OWNER_ONLY). Open ones first."""
    return sorted(store.disputes.values(), key=lambda d: (d["status"] != "open", -d["created"]))


@app.post("/api/disputes/{did}/{action}")
async def settle_dispute(did: str, action: str, body: dict):
    try:
        rec = disputes.resolve(did, action, body.get("rate"), body.get("qty"))
    except KeyError:
        raise HTTPException(404, "unknown dispute") from None
    except disputes.DisputeError as e:
        raise HTTPException(409, str(e)) from None
    except ValueError:
        raise HTTPException(409, "rate and quantity must be numbers") from None
    await store.save()
    return rec


@app.get("/api/summary")
def summary():
    return store.summary()


@app.post("/api/owner/ask")
async def owner_ask(body: dict, request: Request):
    """Owner-only (see auth.OWNER_ONLY): forwards a question to the deployed arhtiya agent."""
    question = str(body.get("question", "")).strip()[:500]
    if not question:
        raise HTTPException(400, "question is empty")
    import asyncio
    import hashlib

    from . import owner_agent
    user = "owner-" + hashlib.sha256(str(request.scope.get("bolibook_user", "local")).encode()).hexdigest()[:12]
    try:
        answer = await asyncio.to_thread(owner_agent.ask, question, user)
    except Exception as e:
        print("ask failed:", type(e).__name__, str(e)[:300])
        raise HTTPException(502, "The owner agent could not be reached. Try again in a moment.") from None
    return {"answer": answer or "The agent returned no answer."}


@app.get("/api/rules")
async def get_rules():
    """Owner-only (see auth.OWNER_ONLY)."""
    from . import settings_source
    await settings_source.refresh()
    return settings_source.current()


@app.post("/api/rules")
async def set_rules(body: dict, request: Request):
    from . import settings_source
    try:
        result = await settings_source.save(body)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    except Exception as e:
        print("rules save failed:", type(e).__name__, str(e)[:300])
        raise HTTPException(502, "The rules could not be saved. The old values are still in force.") from None
    store.log("rules_changed", by=request.scope.get("bolibook_user", "local"), changes=body,
              version=result["version"])
    print("Rules changed:", body, "-> version", result["version"], "by", request.scope.get("bolibook_user", "local"))
    return result


@app.get("/api/waiting")
def waiting_sales():
    from . import waiting
    return waiting.listing()


@app.post("/api/waiting/{approval_id}/{action}")
async def settle_waiting(approval_id: str, action: str):
    from . import settings_source, waiting
    if action not in ("confirm", "cancel"):
        raise HTTPException(400, "action must be confirm or cancel")
    await settings_source.refresh()
    try:
        result = getattr(waiting, action)(approval_id)
    except waiting.WaitingError as e:
        raise HTTPException(409, str(e)) from None
    await store.save()
    return result


@app.get("/api/today")
def today_sales():
    """Today's bookings (India time), newest first."""
    import datetime
    ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    today = datetime.datetime.now(ist).date()
    rows = []
    for s in sorted(store.slips.values(), key=lambda s: -s["created"]):
        when = datetime.datetime.fromtimestamp(s["created"], ist)
        if when.date() == today:
            rows.append({"lot": s["lot"], "buyer": s["buyer"], "farmer": s["farmer"], "qty": s["qty"],
                         "rate": s["rate"], "amount": s["gross"], "time": when.strftime("%H:%M"),
                         "farmer_status": s.get("farmer_status", "awaiting")})
    return rows


@app.get("/api/slips")
def slips():
    return list(reversed(list(store.slips.values())))


@app.get("/api/audit")
def audit():
    return store.audit[-200:]


@app.post("/api/dev/simulate-approval")
async def simulate_approval():
    """Dev helper: raise the Garg Traders / Lot 14 exception so the owner screen can be tried without voice."""
    if os.getenv("K_SERVICE"):
        raise HTTPException(404, "not available when deployed")
    import asyncio

    from . import tools
    st = tools.new_state()
    tools.check_rules(st, 14, "Garg Traders", 4000, 42)
    tools.check_buyer_credit(st)
    task = asyncio.create_task(tools.request_approval(st, 14))
    _background.add(task)               # keep a reference so the task is not collected early
    task.add_done_callback(_background.discard)
    await asyncio.sleep(0.05)
    return {"ok": True}


@app.post("/api/reset")
async def reset():
    store.reset()
    await store.save()
    return {"ok": True}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    # imported late so the pages work without the SDK; VOICE_ENGINE=adk switches to the ADK agent
    if os.getenv("VOICE_ENGINE", "direct").strip().lower() == "adk":
        from .adk_bridge import AdkBridge as LiveBridge
    else:
        from .agent import LiveBridge
    try:
        await LiveBridge(ws).run()
    except Exception as e:  # surface connection/model errors to the page
        with contextlib.suppress(Exception):
            await ws.send_text(json.dumps({"type": "error", "message": f"{type(e).__name__}: {e}"}))


@app.get("/")
def index():
    return FileResponse(FRONTEND / "index.html")


@app.get("/owner")
def owner():
    return FileResponse(FRONTEND / "owner.html")


@app.get("/logout")
def logout_without_sign_in():
    return RedirectResponse("/")


@app.get("/farmer")
def farmer():
    return FileResponse(FRONTEND / "farmer.html")


app.mount("/static", StaticFiles(directory=FRONTEND), name="static")
