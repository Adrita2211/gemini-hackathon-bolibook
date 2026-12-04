import asyncio

import pytest

from backend import tools
from backend.store import store


@pytest.fixture(autouse=True)
def fresh():
    store.reset()
    tools.APPROVAL_TIMEOUT_S = 2
    yield


def run(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(coro)


def test_inr_grouping():
    assert tools.inr(168000) == "₹1,68,000"
    assert tools.inr(950) == "₹950"
    assert tools.inr(12345678) == "₹1,23,45,678"


def test_happy_path_small_buyer():
    st = tools.new_state()
    assert tools.lookup_lot(st, 14)["found"]
    r = tools.check_rules(st, 14, "Singh Brothers", 4000, 42)
    assert r["ok"] and r["amount"] == 168000
    c = tools.check_buyer_credit(st)
    assert not c["needs_approval"]
    b = tools.book_sale(st, 14, confirmed_by_clerk=True)
    assert b["booked"]
    s = b["slip"]
    assert s["commission"] == 4200 and s["market_fee"] == 1680 and s["labour"] == 84
    assert tools.update_ledger(st)["updated"]
    assert tools.notify_farmer(st)["notified"]
    assert len(store.messages) == 1
    assert store.buyers["Singh Brothers"]["outstanding"] == 100000 + 168000 + 1680
    # idempotent
    assert tools.update_ledger(st)["already_done"]
    assert tools.notify_farmer(st)["already_done"]


def test_duplicate_lot_blocked():
    st = tools.new_state()
    tools.check_rules(st, 14, "Singh Brothers", 4000, 42)
    tools.check_buyer_credit(st)
    tools.book_sale(st, 14, confirmed_by_clerk=True)
    st2 = tools.new_state()
    r = tools.check_rules(st2, 14, "Singh Brothers", 4000, 42)
    assert not r["ok"] and r["duplicate"]


def test_missing_fields_and_unknown_buyer():
    st = tools.new_state()
    assert tools.check_rules(st, 14, None, 4000, 42)["missing"] == ["buyer"]
    assert tools.check_rules(st, 14, "Zzzz Corp", 4000, 42)["unknown_buyer"]


def test_spoken_buyer_fuzzy_match():
    assert tools.match_buyer("garg traders")[0] == "Garg Traders"
    assert tools.match_buyer("Mittal and Sons")[0] == "Mittal & Sons"
    assert tools.match_buyer("R K Foods")[0] == "R.K. Foods"


def test_unusual_rate_needs_reconfirmation():
    st = tools.new_state()
    r = tools.check_rules(st, 14, "Singh Brothers", 400, 42)  # misheard 4000 as 400
    assert not r["ok"] and r["confirm_with_clerk"]
    r2 = tools.check_rules(st, 14, "Singh Brothers", 400, 42, rate_reconfirmed=True)
    assert r2["ok"]


def test_msp_rule_routes_to_approval():
    st = tools.new_state()
    r = tools.check_rules(st, 5, "Singh Brothers", 2300, 58)  # wheat below MSP 2425
    assert r["ok"] and r["below_msp_needs_approval"]
    c = tools.check_buyer_credit(st)
    assert c["needs_approval"]


def test_quantity_over_declared_blocked():
    st = tools.new_state()
    assert not tools.check_rules(st, 14, "Singh Brothers", 4000, 60)["ok"]


def test_over_limit_buyer_blocks_booking_until_approved():
    st = tools.new_state()
    tools.check_rules(st, 14, "Garg Traders", 4000, 42)
    c = tools.check_buyer_credit(st)
    assert c["needs_approval"] and len(c["reasons"]) == 2
    b = tools.book_sale(st, 14, confirmed_by_clerk=True)
    assert not b["booked"] and "approval" in b["error"].lower()


def test_approval_flow_approve_with_advance():
    async def scenario():
        st = tools.new_state()
        tools.check_rules(st, 14, "Garg Traders", 4000, 42)
        tools.check_buyer_credit(st)
        task = asyncio.create_task(tools.request_approval(st, 14))
        await asyncio.sleep(0.05)
        aid = next(iter(store.approvals))
        store.decide_approval(aid, "approve_advance")
        res = await task
        assert res["decision"] == "approved_advance" and res["advance_pct"] == 50
        b = tools.book_sale(st, 14, confirmed_by_clerk=True)
        assert b["booked"] and b["slip"]["advance_due"] == round(168000 * 1.01 * 0.5, 2)
    run(scenario())


def test_approval_rejected_and_timeout():
    async def scenario():
        st = tools.new_state()
        tools.check_rules(st, 14, "Garg Traders", 4000, 42)
        tools.check_buyer_credit(st)
        task = asyncio.create_task(tools.request_approval(st, 14))
        await asyncio.sleep(0.05)
        store.decide_approval(next(iter(store.approvals)), "reject")
        assert (await task)["decision"] == "rejected"
        assert not tools.book_sale(st, 14, confirmed_by_clerk=True)["booked"]
        # timeout path
        st2 = tools.new_state()
        tools.check_rules(st2, 14, "Garg Traders", 4000, 42)
        tools.check_buyer_credit(st2)
        assert (await tools.request_approval(st2, 14))["decision"] == "timeout"
    run(scenario())


def test_clerk_must_confirm_and_undo():
    st = tools.new_state()
    tools.check_rules(st, 14, "Singh Brothers", 4000, 42)
    tools.check_buyer_credit(st)
    assert not tools.book_sale(st, 14, confirmed_by_clerk=False)["booked"]
    tools.book_sale(st, 14, confirmed_by_clerk=True)
    tools.update_ledger(st)
    out_before = store.buyers["Singh Brothers"]["outstanding"]
    assert tools.undo_entry(st, 14)["what"] == "booked sale reversed"
    assert store.lots[14]["status"] == "unsold"
    assert store.buyers["Singh Brothers"]["outstanding"] == out_before - 168000 - 1680


def test_unknown_tool_and_bad_args_do_not_crash():
    async def scenario():
        st = tools.new_state()
        assert "error" in await tools.run_tool("nope", {}, st)
        assert "error" in await tools.run_tool("lookup_lot", {"lot_number": "abc"}, st)
    run(scenario())


def test_short_quantity_must_be_said_again():
    st = tools.new_state()
    r = tools.check_rules(st, 15, "Singh Brothers", 4000, 8)   # lot 15 declares 30
    assert not r["ok"] and "Quantity" in r["confirm_with_clerk"][0]
    tools.check_buyer_credit(st)
    assert not tools.book_sale(st, 15, confirmed_by_clerk=True)["booked"]
    assert tools.check_rules(st, 15, "Singh Brothers", 4000, 8, qty_reconfirmed=True)["ok"]
    assert tools.check_rules(tools.new_state(), 15, "Singh Brothers", 4000, 28)["ok"]


def test_buyer_name_variants_match_and_strangers_do_not():
    for said, expected in (("Garg Trading Company", "Garg Traders"), ("Garg and Sons", "Garg Traders"),
                           ("Mittal Brothers", "Mittal & Sons"), ("Singh Trading Co", "Singh Brothers"),
                           ("Sharma Traders", "Sharma Grain Co"), ("Kaur Agro", "Kaur Agro"), ("R K Foods", "R.K. Foods")):
        assert tools.match_buyer(said)[0] == expected, said
    for said in ("Zzzz Corp", "Trading Company", "Verma Traders", "Gupta and Sons", ""):
        assert tools.match_buyer(said)[0] is None, said
