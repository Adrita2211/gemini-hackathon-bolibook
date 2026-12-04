"""Two-party confirmation: the farmer answers haan / galat, and the owner settles a galat.

A reversed sale is removed from `slips` (the dispute keeps a copy), so totals, the voice questions and
the arhtiya agent never count it.
"""
import time

from . import seed, tools
from .store import store

REASONS = {"rate": "Rate is wrong", "quantity": "Quantity is wrong", "amount": "Amount is wrong",
           "other": "Something else is wrong"}


class DisputeError(ValueError):
    pass


def farmer_reply(msg_id, text, reason="other"):
    msg = next((m for m in store.messages if m["id"] == msg_id), None)
    if msg is None:
        raise KeyError(msg_id)
    if text not in ("haan", "galat"):
        raise DisputeError("reply must be haan or galat")
    if msg["reply"]:
        raise DisputeError("this message already has a reply")
    slip = store.slips.get(msg["slip"])
    if slip is None:
        raise DisputeError("this sale no longer exists")
    msg["reply"] = text
    if text == "haan":
        slip["farmer_status"] = "confirmed"
        store.log("farmer_confirmed", slip=slip["id"])
        return msg
    did = f"D-{len(store.disputes) + 1:03d}"
    store.disputes[did] = {"id": did, "slip": slip["id"], "lot": slip["lot"], "farmer": slip["farmer"],
                           "buyer": slip["buyer"], "crop": slip["crop"], "rate": slip["rate"], "qty": slip["qty"],
                           "amount": slip["gross"], "reason": reason if reason in REASONS else "other",
                           "reason_text": REASONS.get(reason, REASONS["other"]), "status": "open",
                           "created": time.time()}
    slip["farmer_status"] = "disputed"
    store.log("dispute_opened", dispute=did, slip=slip["id"])
    return msg


def _post(slip, sign):
    """Add (+1) or remove (-1) a slip's amounts from the ledger, if it was posted."""
    if slip["ledger_done"]:
        store.buyers[slip["buyer"]]["outstanding"] = round(
            store.buyers[slip["buyer"]]["outstanding"] + sign * slip["buyer_receivable"], 2)
        store.farmer_payable[slip["farmer"]] = round(
            store.farmer_payable.get(slip["farmer"], 0) + sign * slip["farmer_payable"], 2)


def _tell_farmer(farmer, slip_id, text):
    store.messages.append({"id": store.next_msg_id(), "to": farmer, "phone": store.farmers.get(farmer),
                           "slip": slip_id, "text": text, "lang": "pa-Latn", "created": time.time(), "reply": None})


def resolve(dispute_id, action, rate=None, qty=None):
    """Owner decision: keep (sale is right) | correct (new rate and/or quantity) | reverse."""
    d = store.disputes.get(dispute_id)
    if d is None:
        raise KeyError(dispute_id)
    if d["status"] != "open":
        raise DisputeError("this dispute is already settled")
    slip = store.slips.get(d["slip"])
    if slip is None:
        raise DisputeError("the sale slip no longer exists")

    if action == "keep":
        d["status"] = "kept"
        slip["farmer_status"] = "owner confirmed"
        _tell_farmer(slip["farmer"], slip["id"],
                     f"{slip['farmer']} ji, lot {slip['lot']} dobara check kita: {slip['qty']:g} quintal, "
                     f"{tools.inr(slip['rate'])} de bhaa, rakam {tools.inr(slip['gross'])}. Eh sahi hai.")
    elif action == "correct":
        new_rate = float(rate) if rate not in (None, "") else slip["rate"]
        new_qty = float(qty) if qty not in (None, "") else slip["qty"]
        if (new_rate, new_qty) == (slip["rate"], slip["qty"]):
            raise DisputeError("enter a different rate or quantity")
        lot = store.lots[slip["lot"]]
        lo, hi = seed.RULES["rate_band"]
        typical = seed.CROPS[slip["crop"]]["typical_rate"]
        if not typical * lo <= new_rate <= typical * hi:
            raise DisputeError(f"rate looks wrong for {slip['crop']} (usual {tools.inr(typical)})")
        if not 0 < new_qty <= lot["declared_qty"] * (1 + seed.RULES["qty_tolerance_pct"] / 100):
            raise DisputeError(f"quantity must be above 0 and within the declared {lot['declared_qty']} quintal")
        advance_share = slip["advance_due"] > 0
        _post(slip, -1)
        slip.update(rate=new_rate, qty=new_qty, **tools.price(new_rate, new_qty, advance_share, slip.get("terms")))
        _post(slip, +1)
        slip["farmer_status"] = "awaiting"
        d.update(status="corrected", new_rate=new_rate, new_qty=new_qty, new_amount=slip["gross"])
        _tell_farmer(slip["farmer"], slip["id"], "Theek kita gaya. " + tools.farmer_message(slip))
    elif action == "reverse":
        _post(slip, -1)
        del store.slips[slip["id"]]
        store.lots[slip["lot"]]["status"] = "unsold"
        d.update(status="reversed", reversed_slip=dict(slip))
        _tell_farmer(slip["farmer"], slip["id"],
                     f"{slip['farmer']} ji, lot {slip['lot']} di bikri radd kar ditti gayi hai.")
    else:
        raise DisputeError("action must be keep, correct or reverse")
    d["settled"] = time.time()
    store.log("dispute_settled", dispute=dispute_id, action=action)
    return d
