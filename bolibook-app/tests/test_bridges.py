"""The two voice bridges (direct Live API and ADK) with a stand-in browser and a stand-in model."""
import asyncio
import json
import time
from types import SimpleNamespace as NS

import pytest

from backend import adk_bridge, agent, tools
from backend.store import store


class FakeWS:
    """The browser side of the WebSocket."""

    def __init__(self, role="owner", ask_only=False):
        self.scope = {"bolibook_role": role, "query_string": b"mode=ask" if ask_only else b""}
        self.texts, self.audio, self.inbox = [], [], asyncio.Queue()

    async def send_text(self, s):
        self.texts.append(json.loads(s))

    async def send_bytes(self, b):
        self.audio.append(b)

    async def receive(self):
        return await self.inbox.get()

    def sent(self, kind):
        return [t for t in self.texts if t["type"] == kind]


def browser_script(ws, *items):
    for item in items:
        ws.inbox.put_nowait(item)
    ws.inbox.put_nowait({"type": "websocket.disconnect"})


def text_msg(**data):
    return {"type": "websocket.receive", "text": json.dumps(data)}


class FakeSession:
    """The model side of the direct Live API connection."""

    def __init__(self, batches=()):
        self.batches, self.sent, self.responses = list(batches), [], []

    async def send_realtime_input(self, **kw):
        self.sent.append(kw)

    async def send_tool_response(self, **kw):
        self.responses.append(kw)

    def receive(self):
        batch = self.batches.pop(0) if self.batches else []

        async def gen():
            for m in batch:
                yield m
        return gen()


@pytest.fixture(autouse=True)
def fresh():
    store.reset()
    yield
    store.reset()


# ------------------------------------------------------------ direct engine
def test_browser_audio_text_end_and_reset_reach_the_model():
    ws = FakeWS()
    bridge, session = agent.LiveBridge(ws), FakeSession()
    bridge.state["draft"] = {"lot": 1}
    browser_script(ws, {"type": "websocket.receive", "bytes": b"\x00\x01"}, text_msg(type="text", text="hello"),
                   text_msg(type="end"), text_msg(type="reset"))
    asyncio.run(bridge._from_browser(session))
    kinds = [list(call) for call in session.sent]
    assert kinds == [["audio"], ["text"], ["audio_stream_end"]]
    assert session.sent[1]["text"] == "hello" and bridge.t_end is not None
    assert bridge.state["draft"] is None and ws.sent("state")      # reset cleared the entry


def model_message(**server_content):
    return NS(server_content=NS(**{"interrupted": False, "input_transcription": None, "output_transcription": None,
                                   "model_turn": None, "turn_complete": False, **server_content}), tool_call=None)


def test_model_events_become_page_events_and_audio():
    ws, session = FakeWS(), FakeSession()
    session.batches = [[
        model_message(interrupted=True, input_transcription=NS(text="lot 14")),
        model_message(output_transcription=NS(text="confirm?"),
                      model_turn=NS(parts=[NS(inline_data=NS(data=b"pcm")), NS(inline_data=None)]),
                      turn_complete=True),
    ]]
    bridge = agent.LiveBridge(ws)
    bridge.t_end = time.perf_counter()
    asyncio.run(bridge._from_model(session))
    assert ws.audio == [b"pcm"]
    assert [t["type"] for t in ws.texts] == ["interrupted", "transcript", "transcript", "latency", "turn_complete"]
    assert ws.sent("transcript")[0]["who"] == "clerk" and ws.sent("transcript")[1]["who"] == "bolibook"
    assert bridge.t_end is None


def test_tool_call_from_the_model_runs_the_tool_and_answers_it():
    ws, session = FakeWS(), FakeSession()
    call = NS(id="c1", name="lookup_lot", args={"lot_number": 14})
    session.batches = [[NS(server_content=None, tool_call=NS(function_calls=[call]))]]

    async def scenario():
        bridge = agent.LiveBridge(ws)
        await bridge._from_model(session)
        await asyncio.sleep(0.2)             # the tool runs as its own task
    asyncio.run(scenario())
    assert [t["name"] for t in ws.sent("tool_end")] == ["lookup_lot"]
    response = session.responses[0]["function_responses"][0]
    assert response.name == "lookup_lot" and "Gurpreet Singh" in response.response["result"]["message"]


def test_execute_applies_role_and_read_only_rules():
    async def run(role, ask_only, name, args):
        return await agent.LiveBridge(FakeWS(role, ask_only)).execute(name, args)

    booking = {"lot_number": 14, "confirmed_by_clerk": True}
    assert "read-only" in asyncio.run(run("owner", True, "book_sale", booking))["error"]
    assert "Only the owner" in asyncio.run(run("clerk", False, "get_buyer_credit", {"buyer": "Garg Traders"}))["error"]
    assert asyncio.run(run("owner", False, "get_buyer_credit", {"buyer": "Garg Traders"}))["found"]
    assert asyncio.run(run("clerk", False, "get_recent_sales", {}))["count"] == 0


def test_a_wording_failure_never_breaks_a_tool(monkeypatch):
    monkeypatch.setattr(agent, "explain", lambda *a: 1 / 0)
    result = asyncio.run(agent.LiveBridge(FakeWS()).execute("lookup_lot", {"lot_number": 14}))
    assert result["found"] and "message" not in result
    assert any(entry["kind"] == "explain_error" for entry in store.audit)


def test_run_announces_ready_and_ends_when_the_browser_leaves(monkeypatch):
    session = FakeSession()

    class Connection:
        async def __aenter__(self):
            return session

        async def __aexit__(self, *exc):
            return False

    client = NS(aio=NS(live=NS(connect=lambda model, config: Connection())))
    monkeypatch.setattr(agent, "make_client", lambda: client)
    ws = FakeWS()
    browser_script(ws)
    asyncio.run(asyncio.wait_for(agent.LiveBridge(ws).run(), 5))
    assert ws.sent("ready")[0]["model"] == agent.MODEL


def test_client_uses_an_api_key_or_vertex(monkeypatch):
    made = []
    monkeypatch.setattr(agent.genai, "Client", lambda **kw: made.append(kw) or kw)
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    assert agent.make_client() == {"api_key": "abc"}
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "proj")
    assert agent.make_client() == {"vertexai": True, "project": "proj", "location": "us-central1"}


def test_declarations_are_valid_and_unique():
    names = [d["name"] for d in agent.DECLARATIONS]
    assert len(names) == len(set(names))
    for declaration in agent.DECLARATIONS:
        assert declaration["parameters"]["type"] == "OBJECT" and declaration["description"]
    config = agent.make_config("clerk", ask_only=False)
    assert config.system_instruction == agent.INSTRUCTIONS
    assert agent.make_config("owner", ask_only=True).system_instruction == agent.ASK_INSTRUCTIONS


# ------------------------------------------------------------ ADK engine
class RecordingBridge:
    def __init__(self, role="owner", ask_only=False):
        self.role, self.ask_only, self.calls = role, ask_only, []

    async def execute(self, name, args):
        self.calls.append((name, args))
        return {"ok": True}


def test_adk_tools_follow_the_role_and_drop_empty_arguments():
    owner = {f.__name__ for f in adk_bridge.make_tools(RecordingBridge("owner"))}
    clerk = {f.__name__ for f in adk_bridge.make_tools(RecordingBridge("clerk"))}
    asking = {f.__name__ for f in adk_bridge.make_tools(RecordingBridge("owner", ask_only=True))}
    assert {"book_sale", "get_overdue_buyers", "get_buyer_credit"} <= owner
    assert "get_overdue_buyers" not in clerk and "get_recent_sales" in clerk and "book_sale" in clerk
    assert asking == {"get_overdue_buyers", "get_buyer_credit", "get_todays_summary", "get_recent_sales"}

    bridge = RecordingBridge()
    by_name = {f.__name__: f for f in adk_bridge.make_tools(bridge)}

    async def scenario():
        await by_name["check_rules"](lot_number=14, buyer="Garg Traders", rate_per_quintal=4000, quantity_quintal=42)
        await by_name["undo_entry"]()
        await by_name["get_overdue_buyers"](min_days=30)
    asyncio.run(scenario())
    assert bridge.calls == [
        ("check_rules", {"lot_number": 14, "buyer": "Garg Traders", "rate_per_quintal": 4000, "quantity_quintal": 42}),
        ("undo_entry", {}), ("get_overdue_buyers", {"min_days": 30})]


def test_adk_agent_is_built_with_the_matching_instruction():
    assert adk_bridge.make_agent(RecordingBridge()).instruction == agent.INSTRUCTIONS
    assert adk_bridge.make_agent(RecordingBridge(ask_only=True)).instruction == agent.ASK_INSTRUCTIONS


class FakeQueue:
    def __init__(self):
        self.items, self.closed = [], False

    def send_realtime(self, blob):
        self.items.append(("audio", len(blob.data)))

    def send_content(self, content):
        self.items.append(("text", content.parts[0].text))

    def close(self):
        self.closed = True


def test_adk_browser_messages_reach_the_queue():
    ws, queue = FakeWS(), FakeQueue()
    bridge = adk_bridge.AdkBridge(ws)
    bridge.state["draft"] = {"lot": 1}
    browser_script(ws, {"type": "websocket.receive", "bytes": b"\x00\x00"}, text_msg(type="text", text="hi"),
                   text_msg(type="end"), text_msg(type="reset"))
    asyncio.run(bridge._to_agent(queue))
    assert queue.items == [("audio", 2), ("text", "hi"), ("audio", len(adk_bridge.SILENCE.data))]
    assert bridge.state["draft"] is None


def adk_event(**kw):
    return NS(**{"interrupted": False, "input_transcription": None, "output_transcription": None, "partial": False,
                 "content": None, "turn_complete": False, **kw})


def test_adk_events_are_sent_once_each():
    async def events():
        yield adk_event(interrupted=True)
        yield adk_event(output_transcription=NS(text="Lot "), partial=True)
        yield adk_event(output_transcription=NS(text="14"), partial=True)
        yield adk_event(output_transcription=NS(text="Lot 14"), partial=False)    # repeats the pieces: skipped
        yield adk_event(input_transcription=NS(text="haan"), partial=False)       # no pieces came first: sent
        yield adk_event(content=NS(parts=[NS(inline_data=NS(data=b"pcm"))]), turn_complete=True)

    ws = FakeWS()
    bridge = adk_bridge.AdkBridge(ws)
    bridge.t_end = time.perf_counter()
    asyncio.run(bridge._from_agent(events()))
    said = [(t["who"], t["text"]) for t in ws.sent("transcript")]
    assert said == [("bolibook", "Lot "), ("bolibook", "14"), ("clerk", "haan")]
    assert ws.audio == [b"pcm"] and ws.sent("latency") and ws.sent("interrupted") and ws.sent("turn_complete")


def test_adk_run_reports_ready_and_surfaces_engine_errors(monkeypatch):
    class Runner:
        def __init__(self, **kw):
            pass

        def run_live(self, **kw):
            async def gen():
                if Runner.fail:
                    raise RuntimeError("model unavailable")
                yield adk_event(turn_complete=True)
            return gen()

    monkeypatch.setattr(adk_bridge, "Runner", Runner)
    Runner.fail = False
    ws = FakeWS()
    asyncio.run(asyncio.wait_for(adk_bridge.AdkBridge(ws).run(), 5))
    assert "(ADK)" in ws.sent("ready")[0]["model"]
    Runner.fail = True
    with pytest.raises(RuntimeError, match="model unavailable"):
        asyncio.run(asyncio.wait_for(adk_bridge.AdkBridge(FakeWS()).run(), 5))


def test_tools_still_work_through_the_bridge_end_to_end():
    """A clerk's full sale through the bridge's own tool runner, without a model."""
    async def scenario():
        bridge = agent.LiveBridge(FakeWS("clerk"))
        await bridge.execute("check_rules", {"lot_number": 6, "buyer": "Singh Brothers",
                                             "rate_per_quintal": 4000, "quantity_quintal": 22})
        await bridge.execute("check_buyer_credit", {})
        booked = await bridge.execute("book_sale", {"lot_number": 6, "confirmed_by_clerk": True})
        await bridge.execute("update_ledger", {})
        await bridge.execute("notify_farmer", {})
        return booked, bridge
    booked, bridge = asyncio.run(scenario())
    assert booked["booked"] and "Sale booked" in booked["message"]
    assert store.lots[6]["status"] == "sold" and len(store.messages) == 1
    assert bridge._view()["slip"]["id"] == booked["slip"]["id"]
    assert tools.inr(booked["slip"]["gross"]) == "₹88,000"
