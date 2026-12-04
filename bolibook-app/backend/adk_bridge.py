"""The voice agent built with ADK (Runner.run_live). Switch on with VOICE_ENGINE=adk.

Same instructions, same tools, same role and read-only rules and the same messages to the browser as
the direct bridge in agent.py: only the engine differs. The tool functions below exist so ADK can
describe them to the model; all behaviour is in LiveBridge.execute.
"""
import asyncio
import json
import os
import time
from typing import Optional

if not os.getenv("GEMINI_API_KEY", "").strip():     # ADK reads these to choose Vertex AI
    os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "true")
    os.environ.setdefault("GOOGLE_GENAI_USE_ENTERPRISE", "true")
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", "bolibook")
    os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "us-central1")

from google.adk.agents import Agent, LiveRequestQueue
from google.adk.agents.run_config import RunConfig, StreamingMode
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from .agent import ASK_INSTRUCTIONS, INSTRUCTIONS, MODEL, VOICE, LiveBridge, tool_declarations
from .tools import new_state

# 16 kHz, 16-bit mono silence: lets the model's voice detection notice that the button was released
SILENCE = types.Blob(data=bytes(32000), mime_type="audio/pcm;rate=16000")


def make_tools(bridge):
    async def call(name, **args):
        return await bridge.execute(name, {k: v for k, v in args.items() if v is not None})

    async def lookup_lot(lot_number: int) -> dict:
        """Look up an auction lot: farmer, crop, declared quantity, status."""
        return await call("lookup_lot", lot_number=lot_number)

    async def check_rules(lot_number: int, buyer: str, rate_per_quintal: float, quantity_quintal: float,
                          rate_reconfirmed: Optional[bool] = None, qty_reconfirmed: Optional[bool] = None) -> dict:
        """Validate a spoken sale: duplicate lot, missing fields, quantity, MSP, unusual rate.
        rate_per_quintal is in rupees. rate_reconfirmed is true only after the clerk confirmed an unusual rate; qty_reconfirmed only after the clerk
        said an unusual quantity again."""
        return await call("check_rules", lot_number=lot_number, buyer=buyer, rate_per_quintal=rate_per_quintal,
                          quantity_quintal=quantity_quintal, rate_reconfirmed=rate_reconfirmed,
                          qty_reconfirmed=qty_reconfirmed)

    async def check_buyer_credit(buyer: Optional[str] = None, sale_amount: Optional[float] = None) -> dict:
        """Check the buyer's credit limit, outstanding and overdue days for the current sale entry."""
        return await call("check_buyer_credit", buyer=buyer, sale_amount=sale_amount)

    async def request_approval(lot_number: Optional[int] = None, reason: Optional[str] = None) -> dict:
        """Ask the owner to approve an exception such as over-limit credit. Waits for the answer."""
        return await call("request_approval", lot_number=lot_number, reason=reason)

    async def book_sale(lot_number: int, confirmed_by_clerk: bool) -> dict:
        """Book the sale slip. Only after the clerk confirmed the read-back."""
        return await call("book_sale", lot_number=lot_number, confirmed_by_clerk=confirmed_by_clerk)

    async def update_ledger(slip_id: Optional[str] = None) -> dict:
        """Post the booked sale to the buyer and farmer ledger."""
        return await call("update_ledger", slip_id=slip_id)

    async def notify_farmer(slip_id: Optional[str] = None) -> dict:
        """Send the farmer a confirmation of price, quantity and amount."""
        return await call("notify_farmer", slip_id=slip_id)

    async def undo_entry(lot_number: Optional[int] = None) -> dict:
        """Undo the current entry, or reverse a booked sale for a lot."""
        return await call("undo_entry", lot_number=lot_number)

    async def get_overdue_buyers(min_days: Optional[int] = None) -> dict:
        """Question: which buyers are overdue by more than N days."""
        return await call("get_overdue_buyers", min_days=min_days)

    async def get_buyer_credit(buyer: str) -> dict:
        """Question: what one buyer owes, their limit and overdue amount."""
        return await call("get_buyer_credit", buyer=buyer)

    async def get_todays_summary() -> dict:
        """Question: today's lots, sales and commission."""
        return await call("get_todays_summary")

    async def get_recent_sales(limit: Optional[int] = None) -> dict:
        """Question: the most recent sales booked."""
        return await call("get_recent_sales", limit=limit)

    every = [lookup_lot, check_rules, check_buyer_credit, request_approval, book_sale, update_ledger,
             notify_farmer, undo_entry, get_overdue_buyers, get_buyer_credit, get_todays_summary, get_recent_sales]
    allowed = {d["name"] for d in tool_declarations(bridge.role, bridge.ask_only)}
    return [f for f in every if f.__name__ in allowed]


def make_agent(bridge):
    return Agent(name="bolibook_voice", model=MODEL, tools=make_tools(bridge),
                 instruction=ASK_INSTRUCTIONS if bridge.ask_only else INSTRUCTIONS)


class AdkBridge(LiveBridge):
    async def run(self):
        sessions = InMemorySessionService()
        runner = Runner(agent=make_agent(self), app_name="bolibook", session_service=sessions)
        session = await sessions.create_session(app_name="bolibook", user_id="clerk")
        queue = LiveRequestQueue()
        config = RunConfig(
            streaming_mode=StreamingMode.BIDI, response_modalities=["AUDIO"],
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE))))
        events = runner.run_live(user_id="clerk", session_id=session.id, live_request_queue=queue, run_config=config)
        await self.emit({"type": "ready", "model": f"{MODEL} (ADK)"})
        recv = asyncio.create_task(self._from_agent(events))
        send = asyncio.create_task(self._to_agent(queue))
        try:
            done, _pending = await asyncio.wait({recv, send}, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                if task.exception():
                    raise task.exception()
        finally:
            queue.close()
            for task in (recv, send):
                task.cancel()

    async def _to_agent(self, queue):
        while True:
            msg = await self.ws.receive()
            if msg["type"] == "websocket.disconnect":
                return
            if msg.get("bytes"):
                queue.send_realtime(types.Blob(data=msg["bytes"], mime_type="audio/pcm;rate=16000"))
            elif msg.get("text"):
                data = json.loads(msg["text"])
                if data.get("type") == "end":
                    self.t_end = time.perf_counter()
                    queue.send_realtime(SILENCE)
                elif data.get("type") == "text":
                    self.t_end = time.perf_counter()
                    queue.send_content(types.Content(role="user", parts=[types.Part(text=data["text"])]))
                elif data.get("type") == "reset":
                    self.state.clear()
                    self.state.update(new_state())
                    await self.emit({"type": "state", **self._view()})

    async def _from_agent(self, events):
        streamed = set()   # whose current sentence has already been sent piece by piece
        async for ev in events:
            if ev.interrupted:
                await self.emit({"type": "interrupted"})
            # Pieces arrive as partial events and a final event repeats the sentence. Send the pieces,
            # or the final text if there were none.
            for who, tr in (("clerk", ev.input_transcription), ("bolibook", ev.output_transcription)):
                if not (tr and tr.text):
                    continue
                if ev.partial:
                    streamed.add(who)
                elif who in streamed:
                    streamed.discard(who)
                    continue
                await self.emit({"type": "transcript", "who": who, "text": tr.text})
            for part in (ev.content.parts if ev.content and ev.content.parts else []):
                if part.inline_data and part.inline_data.data:
                    if self.t_end is not None:
                        ms = int((time.perf_counter() - self.t_end) * 1000)
                        self.t_end = None
                        await self.emit({"type": "latency", "ms": ms})
                    await self.ws.send_bytes(part.inline_data.data)
            if ev.turn_complete:
                await self.emit({"type": "turn_complete"})
