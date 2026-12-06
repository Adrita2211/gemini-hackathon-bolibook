"""Sales sent to the owner that are not booked yet.

The voice session holds the entry being spoken, so signing out or a dropped phone used to lose it. The
approval record is saved, so the clerk can come back, see it and confirm. Confirming re-runs every check.
"""
import time

from . import tools
from .store import store

KEEP_SECONDS = 12 * 3600
OPEN = ("pending", "approved", "approved_advance", "rejected")


class WaitingError(ValueError):
    pass


def listing():
    """Newest request per unsold lot that is still open."""
    latest = {}
    for a in sorted(store.approvals.values(), key=lambda a: a["created"]):
        latest[a["lot"]] = a
    rows = []
    for a in latest.values():
        if (a["status"] in OPEN and not a.get("used") and store.lots[a["lot"]]["status"] != "sold"
                and time.time() - a["created"] < KEEP_SECONDS):
            rows.append({k: a[k] for k in ("id", "lot", "buyer", "crop", "qty", "rate", "amount", "status")})
    return sorted(rows, key=lambda r: r["id"], reverse=True)


def _find(approval_id):
    if not any(r["id"] == approval_id for r in listing()):
        raise WaitingError("this sale is no longer waiting")
    return store.approvals[approval_id]


def confirm(approval_id):
    """The clerk's confirmation of an approved sale: check again, then book, post and tell the farmer."""
    a = _find(approval_id)
    if a["status"] not in ("approved", "approved_advance"):
        raise WaitingError("the owner has not approved this sale")
    state = tools.new_state()
    rules = tools.check_rules(state, a["lot"], a["buyer"], a["rate"], a["qty"],
                              rate_reconfirmed=True, qty_reconfirmed=True)   # confirmed when first spoken
    if not rules.get("ok"):
        raise WaitingError("; ".join(rules.get("issues") or ["the sale no longer passes the checks"]))
    credit = tools.check_buyer_credit(state)
    if credit["outstanding"] != a["outstanding"] or state["draft"]["amount"] != a["amount"]:
        raise WaitingError("the buyer's account changed after the approval. Say the sale again to ask the owner")
    state["approval"] = a["status"]
    booked = tools.book_sale(state, a["lot"], confirmed_by_clerk=True)
    if not booked.get("booked"):
        raise WaitingError(booked.get("error", "the sale could not be booked"))
    tools.update_ledger(state)
    tools.notify_farmer(state)
    store.log("waiting_confirmed", approval=approval_id, slip=booked["slip"]["id"])
    return booked["slip"]


def cancel(approval_id):
    a = _find(approval_id)
    if a["status"] == "pending":
        store.decide_approval(approval_id, "reject")
    a["used"] = True
    store.log("waiting_cancelled", approval=approval_id)
    return {"cancelled": approval_id}
