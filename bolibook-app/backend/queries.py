"""Read-only questions the voice agent can answer from the ledger. Credit and money totals are owner-only."""
import datetime

from . import seed
from .store import store
from .tools import inr, match_buyer

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
OWNER_ONLY = {"get_overdue_buyers", "get_buyer_credit", "get_todays_summary"}


def get_overdue_buyers(min_days=None, **_):
    days = int(min_days if min_days is not None else seed.RULES["overdue_days_limit"])
    rows = sorted(({"buyer": n, "overdue_amount": b["overdue_amount"], "overdue_days": b["overdue_days"]}
                   for n, b in store.buyers.items() if b["overdue_days"] > days and b["overdue_amount"] > 0),
                  key=lambda r: -r["overdue_amount"])
    total = sum(r["overdue_amount"] for r in rows)
    return {"min_days": days, "count": len(rows), "total_text": inr(total), "buyers": rows}


def get_buyer_credit(buyer=None, **_):
    name, _score = match_buyer(buyer or "")
    if not name:
        return {"found": False, "error": "No such buyer", "known_buyers": list(store.buyers)}
    b = store.buyers[name]
    return {"found": True, "buyer": name, "limit_text": inr(b["limit"]), "outstanding_text": inr(b["outstanding"]),
            "available_text": inr(max(b["limit"] - b["outstanding"], 0)),
            "overdue_text": inr(b["overdue_amount"]), "overdue_days": b["overdue_days"]}


def get_todays_summary(**_):
    today = datetime.datetime.now(IST).date()
    slips = [s for s in store.slips.values() if datetime.datetime.fromtimestamp(s["created"], IST).date() == today]
    return {"lots": len(slips), "sales_text": inr(sum(s["gross"] for s in slips)),
            "commission_text": inr(sum(s["commission"] for s in slips))}


def get_recent_sales(limit=3, **_):
    slips = sorted(store.slips.values(), key=lambda s: -s["created"])[:max(1, int(limit or 3))]
    return {"count": len(slips), "sales": [
        {"lot": s["lot"], "farmer": s["farmer"], "buyer": s["buyer"], "crop": s["crop"], "qty": s["qty"],
         "rate_text": inr(s["rate"]), "amount_text": inr(s["gross"])} for s in slips]}


QUERIES = {"get_overdue_buyers": get_overdue_buyers, "get_buyer_credit": get_buyer_credit,
           "get_todays_summary": get_todays_summary, "get_recent_sales": get_recent_sales}


def run_query(name, args, role):
    """Returns None if `name` is not a question tool."""
    if name not in QUERIES:
        return None
    if name in OWNER_ONLY and role != "owner":
        return {"error": "Only the owner can ask about credit, overdue or totals. Tell the clerk to ask the owner."}
    try:
        return QUERIES[name](**args)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}
