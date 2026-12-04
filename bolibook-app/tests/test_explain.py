from backend import queries, tools
from backend.explain import explain
from backend.store import store


def say(name, args, st, result=None):
    result = result if result is not None else getattr(tools, name)(st, **args)
    ok, text = explain(name, args, result, st)
    assert text.endswith((".", "!", "?")), text
    for raw in ("{", "[", "_", "needs_approval"):
        assert raw not in text, text
    return ok, text


def test_rules_read_as_sentences():
    store.reset()
    st = tools.new_state()
    ok, text = say("check_rules", {"lot_number": 15, "buyer": "Singh Brothers", "rate_per_quintal": 4000,
                                   "quantity_quintal": 8}, st)
    assert not ok and "You said 8 quintal, but lot 15 was declared as 30." in text
    ok, text = say("check_rules", {"lot_number": 14, "buyer": None, "rate_per_quintal": 4000,
                                   "quantity_quintal": 42}, st)
    assert not ok and text == "Please say the buyer."
    say("check_rules", {"lot_number": 14, "buyer": "Garg Traders", "rate_per_quintal": 4000,
                        "quantity_quintal": 42}, st)
    ok, text = say("check_buyer_credit", {}, st)
    assert not ok and "above their limit" in text and "overdue by 34 days" in text
    ok, text = say("book_sale", {"lot_number": 14, "confirmed_by_clerk": True}, st)
    assert not ok and "waiting for the owner" in text
    for decision in ("approved", "approved_advance", "rejected", "timeout"):
        say("request_approval", {}, st, {"decision": decision, "advance_pct": 50})


def test_success_and_questions_read_as_sentences():
    store.reset()
    st = tools.new_state()
    say("lookup_lot", {"lot_number": 14}, st)
    say("check_rules", {"lot_number": 14, "buyer": "Singh Brothers", "rate_per_quintal": 4000,
                        "quantity_quintal": 42}, st)
    say("check_buyer_credit", {}, st)
    assert "Sale booked" in say("book_sale", {"lot_number": 14, "confirmed_by_clerk": True}, st)[1]
    say("update_ledger", {}, st)
    say("notify_farmer", {}, st)
    assert "already sold" in say("lookup_lot", {"lot_number": 14}, st)[1]
    for name, args in (("get_overdue_buyers", {}), ("get_buyer_credit", {"buyer": "Garg Traders"}),
                       ("get_todays_summary", {}), ("get_recent_sales", {})):
        say(name, args, st, queries.run_query(name, args, "owner"))
    say("undo_entry", {"lot_number": 14}, st)
    store.reset()
