"""BoliBook tools. Plain Python: the model decides WHEN to call them, the code
decides what is allowed. Money rules and safety guards live here, not in the prompt.

Each tool takes the per-session `state` dict and returns a JSON-friendly dict.
"""
import difflib
import re
import time

from . import seed
from .store import store

APPROVAL_TIMEOUT_S = 120


def new_state():
    return {"draft": None, "rules_ok": False, "needs_approval": [], "credit": None,
            "approval": None, "slip": None, "last_lot": None}


def inr(n):
    """Indian digit grouping, e.g. 168000 -> 1,68,000"""
    n = round(n)
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        s = head + "," + tail
    return ("-" if n < 0 else "") + "₹" + s


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower().replace("&", "and"))


# words that say "this is a firm" but not which one
GENERIC_WORDS = {"trader", "traders", "trading", "company", "co", "brother", "brothers", "bros", "son", "sons",
                 "and", "food", "foods", "agro", "grain", "enterprise", "enterprises", "firm", "pvt", "ltd", "the"}


def _core(name):
    """The distinctive part of a firm's name: "Garg Trading Company" -> "garg"."""
    words = re.findall(r"[a-z0-9]+", name.lower())
    return "".join(w for w in words if w not in GENERIC_WORDS)


def match_buyer(name):
    """Match a spoken buyer name to a registered buyer. Returns (canonical, score).

    Only the distinctive part of the name counts ("Garg" in "Garg Trading Company"), so that two firms
    sharing "Traders" or "and Sons" are never confused. It must be that part, or a very close hearing
    of it, and must point to exactly one buyer. Otherwise (None, score): ask again rather than guess.
    """
    core = _core(name or "")
    if not core:
        return None, 0.0
    scores = {b: difflib.SequenceMatcher(None, core, _core(b)).ratio() for b in store.buyers}
    close = [b for b, r in scores.items() if r >= 0.85]
    best = max(scores.values(), default=0.0)
    exact = [b for b in store.buyers if _core(b) == core]
    if len(exact) == 1:
        return exact[0], 1.0 if _norm(exact[0]) == _norm(name) else 0.9
    return (close[0], scores[close[0]]) if len(close) == 1 else (None, best)


# ---------------------------------------------------------------- tools

def lookup_lot(state, lot_number=None, **_):
    if lot_number is None:
        return {"found": False, "error": "lot_number missing, ask the clerk for the lot number"}
    lot = store.lots.get(int(lot_number))
    if not lot:
        return {"found": False, "error": f"Lot {lot_number} does not exist"}
    state["last_lot"] = int(lot_number)
    crop = seed.CROPS[lot["crop"]]
    return {"found": True, **lot, "msp_per_quintal": crop["msp"], "typical_rate": crop["typical_rate"]}


def check_rules(state, lot_number=None, buyer=None, rate_per_quintal=None, quantity_quintal=None,
                rate_reconfirmed=False, qty_reconfirmed=False, **_):
    issues, confirms, approvals = [], [], []
    missing = [k for k, v in (("lot_number", lot_number), ("buyer", buyer),
                              ("rate_per_quintal", rate_per_quintal), ("quantity_quintal", quantity_quintal))
               if v in (None, "", 0)]
    if missing:
        state["rules_ok"] = False
        return {"ok": False, "issues": [f"missing: {', '.join(missing)}. Ask the clerk for these"], "missing": missing}

    lot = store.lots.get(int(lot_number))
    if not lot:
        state["rules_ok"] = False
        return {"ok": False, "issues": [f"Lot {lot_number} does not exist"]}
    if lot["status"] == "sold":
        state["rules_ok"] = False
        return {"ok": False, "issues": [f"Lot {lot_number} is already sold (duplicate)"], "duplicate": True}

    canonical, score = match_buyer(buyer)
    if not canonical:
        state["rules_ok"] = False
        return {"ok": False, "issues": [f"Buyer '{buyer}' is not a registered buyer. Ask the clerk to repeat the name"],
                "unknown_buyer": True}

    rate, qty = float(rate_per_quintal), float(quantity_quintal)
    crop = seed.CROPS[lot["crop"]]
    tol = 1 + seed.RULES["qty_tolerance_pct"] / 100
    if qty > lot["declared_qty"] * tol:
        issues.append(f"Quantity {qty:g} qtl is more than the declared {lot['declared_qty']} qtl for this lot")
    if crop["msp"] and rate < crop["msp"]:
        approvals.append(f"The rate of {inr(rate)} is below the minimum support price of {inr(crop['msp'])} "
                         f"for {lot['crop']}.")
    lo, hi = seed.RULES["rate_band"]
    if not (crop["typical_rate"] * lo <= rate <= crop["typical_rate"] * hi) and not rate_reconfirmed:
        confirms.append(f"Rate {inr(rate)} is far from the usual {inr(crop['typical_rate'])} for {lot['crop']}. "
                        "Read the number back digit by digit and ask the clerk to confirm, then call check_rules again "
                        "with rate_reconfirmed=true")

    short = 1 - seed.RULES["qty_short_pct"] / 100
    if qty < lot["declared_qty"] * short and not qty_reconfirmed:
        confirms.append(f"Quantity {qty:g} quintal is much less than the declared {lot['declared_qty']} for lot "
                        f"{lot['lot']}. Ask the clerk to SAY the quantity again, then call check_rules again with "
                        "qty_reconfirmed=true and the number they said")

    ok = not issues and not confirms
    state["draft"] = {"lot": lot["lot"], "farmer": lot["farmer"], "crop": lot["crop"], "buyer": canonical,
                      "rate": rate, "qty": qty, "amount": round(rate * qty, 2),
                      "declared_qty": lot["declared_qty"]}
    state["rules_ok"] = ok
    state["needs_approval"] = approvals
    state["credit"], state["approval"], state["slip"] = None, None, None
    store.log("check_rules", lot=lot["lot"], ok=ok, issues=issues + confirms + approvals)
    return {"ok": ok, "issues": issues, "confirm_with_clerk": confirms, "below_msp_needs_approval": approvals,
            "buyer": canonical, "buyer_match_score": round(score, 2), "amount": state["draft"]["amount"],
            "amount_text": inr(state["draft"]["amount"])}


def check_buyer_credit(state, buyer=None, sale_amount=None, **_):
    d = state.get("draft")
    buyer = buyer or (d and d["buyer"])
    if sale_amount in (None, 0) and d:
        sale_amount = d["amount"]
    canonical, _score = match_buyer(buyer or "")
    if not canonical:
        return {"ok": False, "error": "unknown buyer"}
    b = store.buyers[canonical]
    projected = b["outstanding"] + float(sale_amount)
    reasons = list(state.get("needs_approval", []))
    if projected > b["limit"]:
        reasons.append(f"This sale would take what they owe to {inr(projected)}, above their limit of "
                       f"{inr(b['limit'])}.")
    if b["overdue_days"] > seed.RULES["overdue_days_limit"] and b["overdue_amount"] > 0:
        reasons.append(f"They have {inr(b['overdue_amount'])} overdue by {b['overdue_days']} days.")
    res = {"buyer": canonical, "limit": b["limit"], "outstanding": b["outstanding"],
           "overdue_amount": b["overdue_amount"], "overdue_days": b["overdue_days"],
           "projected_outstanding": projected, "utilisation_pct": round(100 * projected / b["limit"]),
           "needs_approval": bool(reasons), "reasons": reasons}
    state["credit"] = res
    state["approval"] = None
    store.log("check_buyer_credit", buyer=canonical, needs_approval=bool(reasons))
    return res


async def request_approval(state, lot_number=None, reason=None, emit=None, **_):
    d, c = state.get("draft"), state.get("credit")
    if not d or not c:
        return {"error": "Run check_rules and check_buyer_credit first"}
    rec = store.create_approval({
        "lot": d["lot"], "buyer": d["buyer"], "crop": d["crop"], "qty": d["qty"], "rate": d["rate"],
        "amount": d["amount"], "limit": c["limit"], "outstanding": c["outstanding"],
        "overdue_amount": c["overdue_amount"], "overdue_days": c["overdue_days"],
        "reasons": c["reasons"], "note": reason or "",
    })
    store.log("approval_requested", approval=rec["id"], lot=d["lot"])
    await store.save()
    if emit:
        await emit({"type": "approval_pending", "id": rec["id"]})
    rec = await store.wait_approval(rec["id"], APPROVAL_TIMEOUT_S)
    status = rec["status"]
    state["approval"] = status
    if status == "pending":
        return {"decision": "timeout",
                "message": "The arhtiya has not answered yet. Tell the clerk the sale is on hold."}
    return {"decision": status, "advance_pct": seed.RULES["advance_pct"] if status == "approved_advance" else 0}


def _approval_ok(state):
    if not state.get("credit", {}).get("needs_approval"):
        return True
    return state.get("approval") in ("approved", "approved_advance")


PRICE_KEYS = ("commission_pct", "market_fee_pct", "labour_per_quintal", "advance_pct")


def price(rate, qty, with_advance=False, terms=None):
    """Sale slip amounts from the rules (mock formula). `terms` reprices on an earlier sale's percentages."""
    r = terms or {k: seed.RULES[k] for k in PRICE_KEYS}
    gross = round(rate * qty, 2)
    commission = round(gross * r["commission_pct"] / 100, 2)
    market_fee = round(gross * r["market_fee_pct"] / 100, 2)
    labour = round(qty * r["labour_per_quintal"], 2)
    receivable = round(gross + market_fee, 2)
    return {"gross": gross, "commission": commission, "market_fee": market_fee, "labour": labour,
            "buyer_receivable": receivable, "farmer_payable": round(gross - commission - labour, 2),
            "advance_due": round(receivable * r["advance_pct"] / 100, 2) if with_advance else 0,
            "terms": dict(r)}


def book_sale(state, lot_number=None, confirmed_by_clerk=False, **_):
    d = state.get("draft")
    if not d or (lot_number and int(lot_number) != d["lot"]):
        return {"booked": False, "error": "No checked entry for this lot. Run check_rules first"}
    if not state.get("rules_ok"):
        return {"booked": False, "error": "Rule checks have not passed"}
    if state.get("credit") is None:
        return {"booked": False, "error": "Credit check has not been run"}
    if not _approval_ok(state):
        status = state.get("approval") or "not requested"
        return {"booked": False, "error": f"Needs arhtiya approval (status: {status})"}
    if not confirmed_by_clerk:
        return {"booked": False, "error": "Clerk has not confirmed the read-back. Read it back and ask first"}
    lot = store.lots[d["lot"]]
    if lot["status"] == "sold":
        return {"booked": False, "error": "Lot already sold"}

    money = price(d["rate"], d["qty"], state.get("approval") == "approved_advance")
    sid = store.next_slip_id()
    slip = {"id": sid, "lot": d["lot"], "farmer": d["farmer"], "crop": d["crop"], "buyer": d["buyer"],
            "rate": d["rate"], "qty": d["qty"], **money, "ledger_done": False, "notified": False,
            "farmer_status": "awaiting", "created": time.time()}
    store.slips[sid] = slip
    lot["status"] = "sold"
    for a in store.approvals.values():     # these requests are now spent
        if a["lot"] == d["lot"]:
            a["used"] = True
    state["slip"] = sid
    store.log("book_sale", slip=sid, lot=d["lot"])
    return {"booked": True, "slip": slip}


def update_ledger(state, slip_id=None, **_):
    slip = store.slips.get(slip_id or state.get("slip"))
    if not slip:
        return {"updated": False, "error": "No such sale slip"}
    if slip["ledger_done"]:
        return {"updated": True, "already_done": True}
    store.buyers[slip["buyer"]]["outstanding"] += slip["buyer_receivable"]
    store.farmer_payable[slip["farmer"]] = store.farmer_payable.get(slip["farmer"], 0) + slip["farmer_payable"]
    slip["ledger_done"] = True
    store.log("update_ledger", slip=slip["id"])
    return {"updated": True, "buyer_outstanding_now": store.buyers[slip["buyer"]]["outstanding"],
            "farmer_payable_total": store.farmer_payable[slip["farmer"]]}


def farmer_message(slip):
    # Romanised Punjabi template (demo). Swap for a Gurmukhi template + Cloud TTS later.
    return (f"{slip['farmer']} ji, tuhadi {slip['crop']}, {slip['qty']:g} quintal, {inr(slip['rate'])} de bhaa vikki. "
            f"Rakam {inr(slip['gross'])}. Bhugtaan 24 ghante vich. Galat lagge ta \"galat\" likho.")


def notify_farmer(state, slip_id=None, **_):
    slip = store.slips.get(slip_id or state.get("slip"))
    if not slip:
        return {"notified": False, "error": "No such sale slip"}
    if slip["notified"]:
        return {"notified": True, "already_done": True}
    msg = {"id": store.next_msg_id(), "to": slip["farmer"], "phone": store.farmers.get(slip["farmer"]),
           "slip": slip["id"], "text": farmer_message(slip), "lang": "pa-Latn", "created": time.time(),
           "reply": None}
    store.messages.append(msg)
    slip["notified"] = True
    store.log("notify_farmer", slip=slip["id"], msg=msg["id"])
    return {"notified": True, "message": msg["text"]}


def undo_entry(state, lot_number=None, **_):
    n = int(lot_number) if lot_number else (state.get("draft") or {}).get("lot")
    slip = next((s for s in store.slips.values() if s["lot"] == n), None)
    if slip:
        if slip["ledger_done"]:
            store.buyers[slip["buyer"]]["outstanding"] -= slip["buyer_receivable"]
            store.farmer_payable[slip["farmer"]] -= slip["farmer_payable"]
        del store.slips[slip["id"]]
        store.lots[n]["status"] = "unsold"
        store.log("undo_booked", lot=n, slip=slip["id"])
        what = "booked sale reversed"
    else:
        what = "draft cleared"
        store.log("undo_draft", lot=n)
    state.update(new_state())
    return {"undone": True, "lot": n, "what": what}


TOOLS = {
    "lookup_lot": lookup_lot, "check_rules": check_rules, "check_buyer_credit": check_buyer_credit,
    "request_approval": request_approval, "book_sale": book_sale, "update_ledger": update_ledger,
    "notify_farmer": notify_farmer, "undo_entry": undo_entry,
}


async def run_tool(name, args, state, emit=None):
    fn = TOOLS.get(name)
    if not fn:
        return {"error": f"unknown tool {name}"}
    try:
        if name == "request_approval":
            return await fn(state, emit=emit, **args)
        return fn(state, **args)
    except Exception as e:  # never crash the live session on a bad tool call
        store.log("tool_error", tool=name, error=str(e))
        return {"error": f"{type(e).__name__}: {e}"}
