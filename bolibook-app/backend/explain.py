"""Turns a tool result into one plain sentence for the screen and for the voice agent.

Wording only: the rules decide in tools.py, this just says what they decided.
"""
from .tools import inr


def explain(name, args, result, state):
    """Returns (ok, sentence). ok=False means the user has to act or something was refused."""
    r = result or {}
    d = state.get("draft") or {}
    if r.get("error") and name not in ("book_sale",):
        return False, _sentence(r["error"])

    if name == "lookup_lot":
        if not r.get("found"):
            return False, f"Lot {args.get('lot_number')} was not found."
        if r["status"] == "sold":
            return False, f"Lot {r['lot']} is already sold, so it cannot be booked again."
        return True, f"Lot {r['lot']} is {r['farmer']}'s {r['crop']}, declared as {r['declared_qty']} quintal."

    if name == "check_rules":
        if r.get("missing"):
            names = {"lot_number": "lot number", "buyer": "buyer", "rate_per_quintal": "rate",
                     "quantity_quintal": "quantity"}
            return False, "Please say the " + " and the ".join(names[m] for m in r["missing"]) + "."
        if r.get("duplicate"):
            return False, f"Lot {args.get('lot_number')} is already sold, so it cannot be booked again."
        if r.get("unknown_buyer"):
            return False, f"'{args.get('buyer')}' is not a registered buyer. Please say the buyer's name again."
        if r.get("confirm_with_clerk"):
            parts = []
            for c in r["confirm_with_clerk"]:
                if c.startswith("Quantity"):
                    parts.append(f"You said {d.get('qty', 0):g} quintal, but lot {d.get('lot')} was declared as "
                                 f"{d.get('declared_qty')}. Please say the quantity again.")
                else:
                    parts.append(f"{inr(d.get('rate', 0))} is an unusual rate for {d.get('crop')}. "
                                 "Please confirm the rate.")
            return False, " ".join(parts)
        if not r.get("ok"):
            return False, " ".join(_sentence(i) for i in r.get("issues", ["This sale did not pass the checks."]))
        text = f"The sale of {r['amount_text']} to {r['buyer']} passed the rule checks."
        if r.get("below_msp_needs_approval"):
            text += " The rate is below the minimum support price, so the owner must approve it."
        return True, text

    if name == "check_buyer_credit":
        if r.get("needs_approval"):
            return False, f"{r['buyer']} needs the owner's approval. " + " ".join(_sentence(x) for x in r["reasons"])
        return True, f"{r['buyer']} is within the credit limit ({r['utilisation_pct']}% used after this sale)."

    if name == "request_approval":
        advance = f"The owner approved this sale with {r.get('advance_pct')}% paid in advance."
        return {"approved": (True, "The owner approved this sale."),
                "approved_advance": (True, advance),
                "rejected": (False, "The owner rejected this sale, so it will not be booked."),
                }.get(r.get("decision"), (False, "The owner has not answered yet, so the sale is on hold."))

    if name == "book_sale":
        if r.get("booked"):
            s = r["slip"]
            return True, f"Sale booked: lot {s['lot']} to {s['buyer']} for {inr(s['gross'])} (slip {s['id']})."
        why = r.get("error", "")
        if "approval" in why.lower():
            return False, "This sale is waiting for the owner's approval, so it is not booked."
        if "confirm" in why.lower():
            return False, "Please listen to the read-back and confirm before the sale is booked."
        if "already sold" in why.lower():
            return False, "This lot is already sold, so it cannot be booked again."
        return False, "The sale is not booked because the checks are not complete."

    if name == "update_ledger":
        return True, "The buyer's and the farmer's accounts are updated."
    if name == "notify_farmer":
        return True, "The farmer has been sent the price, quantity and amount."
    if name == "undo_entry":
        done = f"The entry for lot {r.get('lot')} has been undone." if r.get("lot") else "The entry has been undone."
        return True, done

    if name == "get_overdue_buyers":
        return True, f"{r['count']} buyers owe {r['total_text']} that is more than {r['min_days']} days overdue."
    if name == "get_buyer_credit":
        if not r.get("found"):
            return False, "That buyer was not found."
        return True, f"{r['buyer']} owes {r['outstanding_text']}, of which {r['overdue_text']} is overdue."
    if name == "get_todays_summary":
        return True, f"Today: {r['lots']} lots, sales of {r['sales_text']}, commission of {r['commission_text']}."
    if name == "get_recent_sales":
        return True, f"Showing the last {r['count']} sales." if r["count"] else "No sales are booked yet."
    return True, "Done."


def _sentence(text):
    text = str(text).strip()
    return text if text.endswith((".", "!", "?")) else text + "."
