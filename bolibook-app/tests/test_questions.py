from backend import owner_agent, queries, tools
from backend.agent import make_config
from backend.store import store


def test_questions_read_the_ledger_and_respect_roles():
    store.reset()
    assert queries.run_query("get_overdue_buyers", {}, "owner")["total_text"] == "₹3,40,000"
    assert queries.run_query("get_buyer_credit", {"buyer": "garg traders"}, "owner")["available_text"] == "₹20,000"
    for name in queries.OWNER_ONLY:
        assert "error" in queries.run_query(name, {"buyer": "Garg Traders"}, "clerk"), name
    assert queries.run_query("get_recent_sales", {}, "clerk")["count"] == 0
    assert queries.run_query("book_sale", {}, "owner") is None
    st = tools.new_state()
    tools.check_rules(st, 14, "Singh Brothers", 4000, 42)
    tools.check_buyer_credit(st)
    tools.book_sale(st, 14, confirmed_by_clerk=True)
    assert queries.run_query("get_todays_summary", {}, "owner")["commission_text"] == "₹4,200"
    store.reset()


def test_clerk_session_is_not_even_offered_owner_tools():
    def names(role):
        return {d.name for d in make_config(role).tools[0].function_declarations}

    assert names("owner") >= queries.OWNER_ONLY
    assert not (queries.OWNER_ONLY & names("clerk")) and "get_recent_sales" in names("clerk")


def test_parse_agent_stream():
    lines = ['data: {"content":{"parts":[{"function_call":{"name":"x"}}]}}', "",
             '{"content":{"parts":[{"text":"hidden","thought":true},{"text":"3 buyers"}]}}']
    assert owner_agent.parse(lines) == "3 buyers"


def test_owner_voice_is_read_only():
    from backend.agent import tool_declarations
    names = {d["name"] for d in tool_declarations("owner", ask_only=True)}
    assert names == set(queries.QUERIES)
    assert {d["name"] for d in tool_declarations("clerk", ask_only=True)} == {"get_recent_sales"}
