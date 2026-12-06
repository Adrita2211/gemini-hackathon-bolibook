"""Bridge between one browser WebSocket and one Gemini Live API session."""
import asyncio
import json
import os
import time

from google import genai
from google.genai import types

from . import settings_source
from .explain import explain
from .queries import OWNER_ONLY, QUERIES, run_query
from .store import store
from .tools import new_state, run_tool

MODEL = os.getenv("LIVE_MODEL", "gemini-3.8-live")
VOICE = os.getenv("LIVE_VOICE", "Zephyr")

INSTRUCTIONS = """You are BoliBook, a voice assistant for the clerk (munim) of a commission agent at a grain-market
auction in Punjab. The clerk speaks Punjabi, Hindi and English mixed, in a noisy yard. Be brief: one or two short
sentences. Answer in the language the clerk used (Punjabi/Hindi/Hinglish).

NUMBERS. Rates are rupees per quintal. Convert Indian number words exactly:
saade untaalis sau = 3950, chaalis sau = 4000, sawa do sau = 225, paune do sau = 175, dhai sau = 250,
dedh sau = 150, paune chaar sau = 375, dedh hazaar = 1500, dhai hazaar = 2500.
(sawa = +1/4, saade = +1/2, paune = -1/4, dedh = 1.5, dhai = 2.5). Never guess a number you did not hear clearly:
ask the clerk to repeat it.
AMBIGUOUS "SAADE" RATES. Only these exact phrases are ambiguous: "saade" + das / bees / tees / chaalis / pachaas /
saath / sattar / assi / nabbe + "sau" (10, 20, 30, 40, 50, 60, 70, 80, 90). People mean either hundreds plus fifty
(saade chaalis sau = 4050) or a half thousand (= 4500). Do not choose. Before calling check_rules, ask once:
"Saade chaalis sau: 4,050 ya 4,500?" (use that number pair and the clerk's words) and use the number they answer.
Every other "saade" rate has ONE meaning and you must NOT ask: saade untaalis sau = 3950, saade paintaalis sau = 4550,
saade chhatti sau = 3650, saade pachattar sau = 7550, and so on (any number that is not a multiple of ten).
Every value (lot, buyer, rate, quantity) must come from THIS sale as you heard it. If one is missing or unclear,
do not call check_rules: ask for it. Never take it from an earlier sale or from the lot's declared quantity.

FLOW for each sale ("Lot 14, Garg Traders, saade untaalis sau, 42 quintal"):
1. Call lookup_lot, then check_rules with lot, buyer, rate and quantity.
   If anything is missing or a rule fails, tell the clerk plainly and stop. If check_rules asks you to confirm the
   rate, read it back digit by digit, wait for a yes, then call check_rules again with rate_reconfirmed=true.
   If it asks about the quantity, ask the clerk to say the quantity again (a yes is not enough), then call
   check_rules with that number and qty_reconfirmed=true.
2. Call check_buyer_credit. If needs_approval is true, tell the clerk that the owner (malik / arhtiya) has been
   asked, then call request_approval and wait. If rejected or timed out, say the sale is on hold and stop.
3. Read back: lot, buyer, rate per quintal, quantity, total amount. Ask the clerk to confirm.
4. ONLY after an explicit yes ("haan", "confirm", "theek hai"), call book_sale with confirmed_by_clerk=true,
   then update_ledger, then notify_farmer. Then say in one sentence that it is booked.
If the clerk corrects you ("nahi nahi, chaalis sau"), take the new value, run check_rules again, and read back again.
"Undo" or "cancel": call undo_entry.
Never invent buyers, lots or amounts. Use only what the tools return.
BUYER NAMES IN TOOL CALLS: always write the buyer's name in English letters, whatever language or script
the user used (for example "गर्ग ट्रेडर्स" or "ਗਰਗ ਟ੍ਰੇਡਰਜ਼" is passed as "Garg Traders"). Your reply still uses
the user's language.
Each tool result has a `message`: tell the user what it means in a natural sentence in their language.
Never read out field names, codes, lists or tool names.

QUESTIONS. The user may also ask about the books instead of reporting a sale ("Garg Traders kitna baaki hai?",
"aaj ka commission?", "last sale kya thi?"). Answer with the question tools (get_...), in one or two sentences,
in the user's language. Asking a question never books or changes anything. If a tool says only the owner may
ask, say so politely. If you have no tool for a question, say you cannot answer it.
"""

ASK_INSTRUCTIONS = """You are BoliBook, answering questions about the books of a grain-market commission agent.
The user speaks Punjabi, Hindi and English mixed. Answer in the user's language in one to three short sentences.
Always use the tools and never invent a number or buyer. This session is read-only: you cannot book, approve,
change or undo anything. If asked to, say it is done on the munim screen or the approval list.
BUYER NAMES IN TOOL CALLS: always write the buyer's name in English letters, whatever language or script
the user used (for example "गर्ग ट्रेडर्स" or "ਗਰਗ ਟ੍ਰੇਡਰਜ਼" is passed as "Garg Traders"). Your reply still uses
the user's language.
"""

def _S(kind, **extra):
    """Schema fragment for a tool parameter."""
    return {"type": kind, **extra}

DECLARATIONS = [
    {"name": "lookup_lot", "description": "Look up an auction lot: farmer, crop, declared quantity, status.",
     "parameters": {"type": "OBJECT", "properties": {"lot_number": _S("INTEGER")}, "required": ["lot_number"]}},
    {"name": "check_rules",
     "description": "Validate a spoken sale: duplicate lot, missing fields, quantity, MSP, unusual rate.",
     "parameters": {"type": "OBJECT", "properties": {
         "lot_number": _S("INTEGER"), "buyer": _S("STRING"),
         "rate_per_quintal": _S("NUMBER", description="rupees per quintal"),
         "quantity_quintal": _S("NUMBER"),
         "rate_reconfirmed": _S("BOOLEAN", description="true only after the clerk confirmed an unusual rate"),
         "qty_reconfirmed": _S("BOOLEAN", description="true only after the clerk repeated an unusual quantity")},
         "required": ["lot_number", "buyer", "rate_per_quintal", "quantity_quintal"]}},
    {"name": "check_buyer_credit",
     "description": "Check the buyer's credit limit, outstanding and overdue days for the current entry.",
     "parameters": {"type": "OBJECT", "properties": {"buyer": _S("STRING"), "sale_amount": _S("NUMBER")}}},
    {"name": "request_approval",
     "description": "Ask the arhtiya (owner) to approve an exception such as over-limit credit. Waits for the answer.",
     "parameters": {"type": "OBJECT", "properties": {"lot_number": _S("INTEGER"), "reason": _S("STRING")}}},
    {"name": "book_sale",
     "description": "Book the sale slip. Only after the clerk confirmed the read-back.",
     "parameters": {"type": "OBJECT", "properties": {
         "lot_number": _S("INTEGER"), "confirmed_by_clerk": _S("BOOLEAN")},
         "required": ["lot_number", "confirmed_by_clerk"]}},
    {"name": "update_ledger", "description": "Post the booked sale to the buyer and farmer ledger.",
     "parameters": {"type": "OBJECT", "properties": {"slip_id": _S("STRING")}}},
    {"name": "notify_farmer", "description": "Send the farmer a confirmation of price, quantity and amount.",
     "parameters": {"type": "OBJECT", "properties": {"slip_id": _S("STRING")}}},
    {"name": "get_overdue_buyers", "description": "Question: which buyers are overdue by more than N days.",
     "parameters": {"type": "OBJECT", "properties": {"min_days": _S("INTEGER")}}},
    {"name": "get_buyer_credit", "description": "Question: what one buyer owes, their limit and overdue amount.",
     "parameters": {"type": "OBJECT", "properties": {"buyer": _S("STRING")}, "required": ["buyer"]}},
    {"name": "get_todays_summary", "description": "Question: today's lots, sales and commission.",
     "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "get_recent_sales", "description": "Question: the most recent sales booked.",
     "parameters": {"type": "OBJECT", "properties": {"limit": _S("INTEGER")}}},
    {"name": "undo_entry", "description": "Undo the current entry, or reverse a booked sale for a lot.",
     "parameters": {"type": "OBJECT", "properties": {"lot_number": _S("INTEGER")}}},
]


def make_client():
    """AI Studio key if GEMINI_API_KEY is set, otherwise Vertex AI using the signed-in Google account
    (gcloud auth application-default login)."""
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if key:
        return genai.Client(api_key=key)
    return genai.Client(vertexai=True, project=os.getenv("GOOGLE_CLOUD_PROJECT", "bolibook"),
                        location=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"))


def tool_declarations(role, ask_only):
    return [d for d in DECLARATIONS
            if (role == "owner" or d["name"] not in OWNER_ONLY) and (not ask_only or d["name"] in QUERIES)]


def make_config(role="owner", ask_only=False):
    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=ASK_INSTRUCTIONS if ask_only else INSTRUCTIONS,
        tools=[types.Tool(function_declarations=tool_declarations(role, ask_only))],
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        session_resumption=types.SessionResumptionConfig(),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE))),
    )


class LiveBridge:
    def __init__(self, ws):
        self.ws = ws
        # set by the sign-in gate; absent only when no sign-in is configured (local use)
        self.role = getattr(ws, "scope", {}).get("bolibook_role", "owner")
        # /ws?mode=ask is the read-only voice used on the owner page
        self.ask_only = b"mode=ask" in getattr(ws, "scope", {}).get("query_string", b"")
        self.state = new_state()
        self.t_end = None          # when the clerk stopped speaking (for the latency badge)
        self.tasks = set()

    async def emit(self, obj):
        await self.ws.send_text(json.dumps(obj))

    async def run(self):
        async with make_client().aio.live.connect(model=MODEL, config=make_config(self.role, self.ask_only)) as session:
            await self.emit({"type": "ready", "model": MODEL})
            recv = asyncio.create_task(self._from_model(session))
            send = asyncio.create_task(self._from_browser(session))
            done, pending = await asyncio.wait({recv, send}, return_when=asyncio.FIRST_COMPLETED)
            for t in pending | self.tasks:
                t.cancel()
            for t in done:
                if t.exception():
                    raise t.exception()

    # ---------------- browser -> model
    async def _from_browser(self, session):
        while True:
            msg = await self.ws.receive()
            if msg["type"] == "websocket.disconnect":
                return
            if msg.get("bytes"):
                await session.send_realtime_input(audio=types.Blob(data=msg["bytes"], mime_type="audio/pcm;rate=16000"))
            elif msg.get("text"):
                data = json.loads(msg["text"])
                kind = data.get("type")
                if kind == "end":
                    self.t_end = time.perf_counter()
                    await session.send_realtime_input(audio_stream_end=True)
                elif kind == "text":
                    self.t_end = time.perf_counter()
                    await session.send_realtime_input(text=data["text"])
                elif kind == "reset":
                    self.state.clear()
                    self.state.update(new_state())
                    await self.emit({"type": "state", **self._view()})

    # ---------------- model -> browser
    async def _from_model(self, session):
        empty_rounds = 0
        while True:
            got = False
            async for msg in session.receive():
                got = True
                sc = msg.server_content
                if sc:
                    if sc.interrupted:
                        await self.emit({"type": "interrupted"})
                    if sc.input_transcription and sc.input_transcription.text:
                        await self.emit({"type": "transcript", "who": "clerk", "text": sc.input_transcription.text})
                    if sc.output_transcription and sc.output_transcription.text:
                        await self.emit({"type": "transcript", "who": "bolibook", "text": sc.output_transcription.text})
                    if sc.model_turn:
                        for part in sc.model_turn.parts or []:
                            if part.inline_data and part.inline_data.data:
                                if self.t_end is not None:
                                    ms = int((time.perf_counter() - self.t_end) * 1000)
                                    self.t_end = None
                                    await self.emit({"type": "latency", "ms": ms})
                                await self.ws.send_bytes(part.inline_data.data)
                    if sc.turn_complete:
                        await self.emit({"type": "turn_complete"})
                if msg.tool_call:
                    t = asyncio.create_task(self._tools(session, msg.tool_call))
                    self.tasks.add(t)
                    t.add_done_callback(self.tasks.discard)
            empty_rounds = 0 if got else empty_rounds + 1
            if empty_rounds >= 3:
                return

    async def execute(self, name, args):
        """Run one tool with the role and read-only rules, report it to the page and save."""
        await settings_source.refresh()   # cached for a minute
        t0 = time.perf_counter()
        await self.emit({"type": "tool_start", "name": name, "args": args})
        result = run_query(name, args, self.role)   # None unless it is a question tool
        if result is None:
            if self.ask_only:   # enforced here, not only by what the model was offered
                result = {"error": "This screen is read-only."}
            else:
                result = await run_tool(name, args, self.state, emit=self.emit)
        ms = int((time.perf_counter() - t0) * 1000)
        try:
            ok, message = explain(name, args, result, self.state)
            result = {**result, "ok_for_user": ok, "message": message}
        except Exception as e:   # wording must never break a sale
            store.log("explain_error", tool=name, error=str(e))
        store.log("tool", name=name, args=args, ms=ms)
        print(f"voice tool {name} role={self.role} ok={result.get('ok_for_user')} {ms}ms")
        await store.save()
        await self.emit({"type": "tool_end", "name": name, "args": args, "result": result, "ms": ms})
        await self.emit({"type": "state", **self._view()})
        return result

    async def _tools(self, session, tool_call):
        responses = []
        for fc in tool_call.function_calls:
            result = await self.execute(fc.name, dict(fc.args or {}))
            responses.append(types.FunctionResponse(id=fc.id, name=fc.name, response={"result": result}))
        await session.send_tool_response(function_responses=responses)

    def _view(self):
        s = self.state
        return {"draft": s["draft"], "rules_ok": s["rules_ok"], "credit": s["credit"],
                "approval": s["approval"], "slip": store.slips.get(s["slip"]) if s["slip"] else None}
