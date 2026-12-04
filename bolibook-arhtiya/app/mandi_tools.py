"""Read-only tools for the arhtiya (commission-agent owner) agent.

Plain Python, no ADK imports, so they can be unit-tested directly.

With BOLIBOOK_DATA=firestore the buyers and sale slips are read from the Firestore database that the
BoliBook voice app writes. Otherwise bundled demo data (`seed_data`) is used. Read errors are
reported to the model, never silently replaced with demo figures.
"""
import datetime
import difflib
import json
import logging
import os
import re

from . import seed_data as seed

# Demo figures for "today" until the agent reads the live ledger.
DEMO_DAY = {"date": "today", "lots": 212, "sales": 7600000, "commission": 190000,
            "top_buyers": [("Singh Brothers", 1450000), ("Sharma Grain Co", 1100000), ("Kaur Agro", 820000)]}


def _inr(n):
    n = int(round(n))
    s = str(abs(n))
    if len(s) > 3:
        s = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", s[:-3]) + "," + s[-3:]
    return ("-" if n < 0 else "") + "₹" + s


IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
_http = None


def _live():
    return os.getenv("BOLIBOOK_DATA", "").strip().lower() == "firestore"


def _session():
    """An authorised HTTP session that presents the client certificate when one is available.

    Agent Identity tokens are certificate-bound, so they are only accepted over an mTLS connection.
    """
    global _http
    if _http is None:
        import google.auth
        from google.auth.transport.requests import AuthorizedSession
        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        session = AuthorizedSession(creds)
        session.configure_mtls_channel()
        _http = session
    return _http


def _value(v):
    """Decode one Firestore REST typed value."""
    kind, val = next(iter(v.items()))
    if kind == "integerValue":
        return int(val)
    if kind == "mapValue":
        return {k: _value(x) for k, x in val.get("fields", {}).items()}
    if kind == "arrayValue":
        return [_value(x) for x in val.get("values", [])]
    if kind == "nullValue":
        return None
    return val


def _read(collection):
    """{document id: data} for a collection, over the Firestore REST API."""
    session = _session()
    host = "firestore.mtls.googleapis.com" if session.is_mtls else "firestore.googleapis.com"
    project = os.getenv("BOLIBOOK_PROJECT", "bolibook")
    url = f"https://{host}/v1/projects/{project}/databases/(default)/documents/{collection}"
    docs, token = {}, None
    while True:
        r = session.get(url, params={"pageSize": 300, **({"pageToken": token} if token else {})}, timeout=20)
        if r.status_code != 200:
            raise RuntimeError(f"Firestore HTTP {r.status_code} (mtls={session.is_mtls}): {r.text[:300]}")
        body = r.json()
        for d in body.get("documents", []):
            docs[d["name"].rsplit("/", 1)[1]] = {k: _value(v) for k, v in d.get("fields", {}).items()}
        token = body.get("nextPageToken")
        if not token:
            return docs


def _rules():
    """The rule numbers: the settings record in the data store when configured, else the bundled demo values.
    Returns (rules, msp by crop, source). Raises if the record is configured but cannot be read."""
    data_store = os.getenv("BOLIBOOK_RULES_STORE", "").strip()
    msp = {c: v["msp"] for c, v in seed.CROPS.items()}
    if not data_store:
        return dict(seed.RULES), msp, "bundled demo rules"
    session = _session()
    host = "discoveryengine.mtls.googleapis.com" if session.is_mtls else "discoveryengine.googleapis.com"
    project = os.getenv("BOLIBOOK_PROJECT", "bolibook")
    r = session.get(f"https://{host}/v1/projects/{project}/locations/global/collections/default_collection/"
                    f"dataStores/{data_store}/branches/default_branch/documents/rules",
                    headers={"x-goog-user-project": project}, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"Rules data store HTTP {r.status_code}: {r.text[:200]}")
    doc = r.json()
    data = doc.get("structData") or json.loads(doc.get("jsonData") or "{}")
    rules = {k: float(data[k]) for k in ("commission_pct", "market_fee_pct", "labour_per_quintal", "advance_pct",
                                         "overdue_days_limit")}
    msp.update({"Wheat": float(data["msp_wheat"]), "Paddy (common)": float(data["msp_paddy_common"]),
                "Maize": float(data["msp_maize"])})
    return rules, msp, f"rules record in the data store (version {data.get('version')})"


def _buyers():
    if not _live():
        return seed.BUYERS
    buyers = _read("buyers")
    if not buyers:
        raise RuntimeError("The live ledger has no buyers yet. Start the voice app once to load it.")
    return buyers


def _source():
    return "live ledger (Firestore)" if _live() else "ledger (mock data)"


def _unavailable(e):
    logging.error("Ledger read failed: %s: %s", type(e).__name__, e)
    return {"error": f"The ledger could not be read: {type(e).__name__}: {e}"}


def _todays_slips():
    today = datetime.datetime.now(IST).date()
    return [s for s in _read("slips").values()
            if datetime.datetime.fromtimestamp(s["created"], IST).date() == today]


# words that say "this is a firm" but not which one
GENERIC_WORDS = {"trader", "traders", "trading", "company", "co", "brother", "brothers", "bros", "son", "sons",
                 "and", "food", "foods", "agro", "grain", "enterprise", "enterprises", "firm", "pvt", "ltd", "the"}


def _core(name):
    """The distinctive part of a firm's name: "Garg Trading Company" -> "garg"."""
    words = re.findall(r"[a-z0-9]+", name.lower())
    return "".join(w for w in words if w not in GENERIC_WORDS)


def _match(name, buyers):
    """The one registered buyer whose distinctive name part matches, else None (never a guess)."""
    core = _core(name or "")
    if not core:
        return None
    exact = [b for b in buyers if _core(b) == core]
    if len(exact) == 1:
        return exact[0]
    close = [b for b in buyers if difflib.SequenceMatcher(None, core, _core(b)).ratio() >= 0.85]
    return close[0] if len(close) == 1 else None


def get_overdue_buyers(min_days: int = -1) -> dict:
    """Lists buyers whose payments are overdue by more than a number of days.

    Use this for questions like "Which buyers are overdue more than 30 days?".

    Args:
        min_days: Only include buyers overdue by MORE than this many days. Leave out to use the firm's rule.

    Returns:
        A dict with the matching buyers (largest overdue first), their total, and a ready-to-read summary.
    """
    try:
        buyers = _buyers()
        if min_days < 0:
            min_days = int(_rules()[0]["overdue_days_limit"])
    except Exception as e:
        return _unavailable(e)
    rows = [{"buyer": n, "overdue_amount": b["overdue_amount"], "overdue_days": b["overdue_days"]}
            for n, b in buyers.items() if b["overdue_days"] > min_days and b["overdue_amount"] > 0]
    rows.sort(key=lambda r: -r["overdue_amount"])
    total = sum(r["overdue_amount"] for r in rows)
    return {"min_days": min_days, "count": len(rows), "total_overdue": total, "total_text": _inr(total),
            "buyers": rows, "source": _source(),
            "summary": f"{len(rows)} buyers, {_inr(total)} overdue more than {min_days} days: "
                       + "; ".join(f"{r['buyer']} {_inr(r['overdue_amount'])} ({r['overdue_days']} days)" for r in rows)}


def get_buyer_credit(buyer_name: str) -> dict:
    """Shows one buyer's credit position: limit, outstanding, overdue amount and days, and utilisation.

    Args:
        buyer_name: The buyer's name as spoken or typed, e.g. "Garg Traders". Spelling can be approximate.

    Returns:
        A dict with the buyer's credit details, or an error if the buyer is not found.
    """
    try:
        buyers = _buyers()
    except Exception as e:
        return _unavailable(e)
    name = _match(buyer_name, buyers)
    if not name:
        return {"found": False, "error": f"No buyer matching '{buyer_name}'.", "known_buyers": list(buyers)}
    b = buyers[name]
    return {"found": True, "buyer": name, "limit": b["limit"], "outstanding": b["outstanding"],
            "available_credit": max(b["limit"] - b["outstanding"], 0),
            "utilisation_pct": round(100 * b["outstanding"] / b["limit"]),
            "overdue_amount": b["overdue_amount"], "overdue_days": b["overdue_days"], "source": _source(),
            "summary": f"{name}: limit {_inr(b['limit'])}, owes {_inr(b['outstanding'])} "
                       f"({round(100 * b['outstanding'] / b['limit'])}% used), "
                       f"{_inr(b['overdue_amount'])} overdue by {b['overdue_days']} days."}


def get_todays_summary() -> dict:
    """Summarises today's auction (India time): lots recorded, total sales, commission earned and top buyers.

    Use this for questions like "What was today's commission?" or "How many lots today?".

    Returns:
        A dict with lots, sales and commission for today and the top buyers, plus the source of the figures.
    """
    if _live():
        try:
            slips = _todays_slips()
        except Exception as e:
            return _unavailable(e)
        by_buyer = {}
        for s in slips:
            by_buyer[s["buyer"]] = by_buyer.get(s["buyer"], 0) + s["gross"]
        d = {"lots": len(slips), "sales": sum(s["gross"] for s in slips),
             "commission": sum(s["commission"] for s in slips),
             "top_buyers": sorted(by_buyer.items(), key=lambda kv: -kv[1])[:3]}
    else:
        d = DEMO_DAY
    return {"lots": d["lots"], "sales": d["sales"], "sales_text": _inr(d["sales"]),
            "commission": d["commission"], "commission_text": _inr(d["commission"]),
            "top_buyers": [{"buyer": b, "amount": a, "amount_text": _inr(a)} for b, a in d["top_buyers"]],
            "source": _source() if _live() else "demo figures until connected to the live ledger",
            "summary": f"{d['lots']} lots, sales {_inr(d['sales'])}, commission {_inr(d['commission'])}."}


def get_fee_rules() -> dict:
    """Returns the fee and commission rules used to price a sale slip, so every calculation can be cited.

    Returns:
        A dict with commission %, market fee %, labour per quintal and the credit rules (demo values).
    """
    try:
        r, _msp, source = _rules()
    except Exception as e:
        return _unavailable(e)
    return {"source": source, "commission_pct": r["commission_pct"], "commission_paid_by": "farmer",
            "market_fee_pct": r["market_fee_pct"], "market_fee_paid_by": "buyer",
            "labour_per_quintal": r["labour_per_quintal"], "labour_paid_by": "farmer",
            "advance_pct_when_approved_with_advance": r["advance_pct"],
            "overdue_days_needing_approval": r["overdue_days_limit"],
            "note": "Mock values for the prototype. Real market rules differ by state and mandi."}


def get_msp(crop: str) -> dict:
    """Looks up the minimum support price (MSP) and the typical auction rate for a crop.

    Args:
        crop: Crop name, e.g. "Wheat", "Paddy (common)", "1121 Basmati" or "Maize".

    Returns:
        A dict with the MSP per quintal (None if the crop has no MSP) and the typical rate (demo values).
    """
    key = next((c for c in seed.CROPS if crop.lower() in c.lower() or c.lower() in crop.lower()), None)
    if not key:
        return {"found": False, "error": f"No data for '{crop}'.", "known_crops": list(seed.CROPS)}
    c = seed.CROPS[key]
    try:
        _r, msp, source = _rules()
    except Exception as e:
        return _unavailable(e)
    return {"found": True, "crop": key, "source": source, "msp_per_quintal": msp[key], "typical_rate_per_quintal": c["typical_rate"],
            "note": "Demo values."}


def get_recent_sales(limit: int = 5) -> dict:
    """Lists the most recent sale slips booked by voice, newest first.

    Use this for questions like "What was the last sale?" or "What did Garg Traders buy today?".

    Args:
        limit: How many slips to return. Defaults to 5.

    Returns:
        A dict with the sale slips (lot, farmer, buyer, crop, rate, quantity, amount, commission).
    """
    if not _live():
        return {"sales": [], "note": "Recent sales are only available from the live ledger."}
    try:
        slips = sorted(_read("slips").values(), key=lambda s: -s["created"])[:max(1, limit)]
    except Exception as e:
        return _unavailable(e)
    return {"sales": [{"slip": s["id"], "lot": s["lot"], "farmer": s["farmer"], "buyer": s["buyer"],
                       "crop": s["crop"], "rate": s["rate"], "qty": s["qty"], "amount": s["gross"],
                       "amount_text": _inr(s["gross"]), "commission": s["commission"],
                       "time": datetime.datetime.fromtimestamp(s["created"], IST).strftime("%d %b %H:%M")}
                      for s in slips], "source": _source()}
