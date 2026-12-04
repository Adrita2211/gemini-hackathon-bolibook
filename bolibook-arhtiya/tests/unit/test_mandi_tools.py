from app import mandi_tools as t


def test_overdue_buyers_matches_deck():
    r = t.get_overdue_buyers(30)
    assert r["count"] == 3
    assert r["total_overdue"] == 340000
    assert [b["buyer"] for b in r["buyers"]] == ["Mittal & Sons", "Garg Traders", "R.K. Foods"]
    assert "₹3,40,000" in r["summary"]


def test_overdue_threshold_is_exclusive_and_adjustable():
    assert t.get_overdue_buyers(40)["count"] == 1      # only Mittal (41 days)
    assert t.get_overdue_buyers(60)["count"] == 0


def test_buyer_credit_fuzzy_name():
    r = t.get_buyer_credit("garg traders")
    assert r["found"] and r["utilisation_pct"] == 96 and r["available_credit"] == 20000
    assert t.get_buyer_credit("Mittal and Sons")["buyer"] == "Mittal & Sons"
    assert t.get_buyer_credit("R K Foods")["buyer"] == "R.K. Foods"


def test_unknown_buyer_does_not_guess():
    r = t.get_buyer_credit("Totally Unknown Pvt Ltd")
    assert r["found"] is False and "Garg Traders" in r["known_buyers"]


def test_todays_summary_and_rules_and_msp():
    s = t.get_todays_summary()
    assert s["lots"] == 212 and s["commission"] == 190000
    assert "demo" in s["source"]
    assert t.get_fee_rules()["commission_pct"] == 2.5
    assert t.get_msp("wheat")["msp_per_quintal"] == 2425
    assert t.get_msp("1121 basmati")["msp_per_quintal"] is None
    assert t.get_msp("dragonfruit")["found"] is False


def test_strangers_are_never_matched_to_a_buyer():
    for said in ("Verma Traders", "Gupta and Sons", "Garg Brothers Agro Zed", "Trading Company"):
        assert t.get_buyer_credit(said)["found"] is False, said
    assert t.get_buyer_credit("Garg Trading Company")["buyer"] == "Garg Traders"
