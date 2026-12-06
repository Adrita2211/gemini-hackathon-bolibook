"""The rule numbers, read from the settings record in a Gemini Enterprise data store.

Enabled by RULES_DATA_STORE=<data store id>. The record is checked before use; if it is missing,
unreadable or has a silly value, the last good rules stay in force and STATUS says why.
"""
import asyncio
import json
import os
import time

from . import seed

# allowed range for every value: a typo in the record must not charge a silly amount
BOUNDS = {
    "commission_pct": (0, 10), "market_fee_pct": (0, 10), "labour_per_quintal": (0, 100), "advance_pct": (0, 100),
    "qty_tolerance_pct": (0, 50), "qty_short_pct": (0, 90), "overdue_days_limit": (0, 365),
    "rate_band_low": (0.1, 1.0), "rate_band_high": (1.0, 5.0),
    "msp_wheat": (500, 20000), "msp_paddy_common": (500, 20000), "msp_maize": (500, 20000),
}
PLAIN = ("commission_pct", "market_fee_pct", "labour_per_quintal", "advance_pct", "qty_tolerance_pct",
         "qty_short_pct", "overdue_days_limit")
MSP = {"msp_wheat": "Wheat", "msp_paddy_common": "Paddy (common)", "msp_maize": "Maize"}
MAX_AGE_S = 60

STATUS = {"source": "built-in", "version": None, "error": None, "checked": 0.0}


def validate(data):
    values = {}
    for key, (low, high) in BOUNDS.items():
        if key not in data:
            raise ValueError(f"'{key}' is missing")
        number = float(data[key])
        if not low <= number <= high:
            raise ValueError(f"'{key}' is {number:g}, outside {low} to {high}")
        values[key] = int(number) if number.is_integer() else number
    values["version"] = data.get("version")
    return values


def apply(values):
    """Update the rules in place, so every module that reads seed.RULES sees them."""
    for key in PLAIN:
        seed.RULES[key] = values[key]
    seed.RULES["rate_band"] = (values["rate_band_low"], values["rate_band_high"])
    for key, crop in MSP.items():
        seed.CROPS[crop]["msp"] = values[key]


def _record(data_store):
    """(authorised session, url, headers) for the settings record."""
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    project = os.getenv("GOOGLE_CLOUD_PROJECT", "bolibook")
    url = (f"https://discoveryengine.googleapis.com/v1/projects/{project}/locations/global/collections/"
           f"default_collection/dataStores/{data_store}/branches/default_branch/documents/rules")
    return AuthorizedSession(creds), url, {"x-goog-user-project": project}


def fetch(data_store):
    session, url, headers = _record(data_store)
    r = session.get(url, headers=headers, timeout=15)
    if r.status_code != 200:
        raise RuntimeError(f"data store HTTP {r.status_code}: {r.text[:200]}")
    doc = r.json()
    return doc.get("structData") or json.loads(doc.get("jsonData") or "{}")


async def refresh(force=False):
    data_store = os.getenv("RULES_DATA_STORE", "").strip()
    if not data_store or (not force and time.time() - STATUS["checked"] < MAX_AGE_S):
        return STATUS
    STATUS["checked"] = time.time()
    try:
        values = validate(await asyncio.to_thread(fetch, data_store))
        apply(values)
        STATUS.update(source="data store", version=values["version"], error=None)
    except Exception as e:   # keep the last good rules
        STATUS["error"] = f"{type(e).__name__}: {e}"
        print("Rules not refreshed:", STATUS["error"])
    return STATUS


def write(data_store, values):
    session, url, headers = _record(data_store)
    r = session.patch(url, headers=headers, json={"id": "rules", "structData": values}, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"data store HTTP {r.status_code}: {r.text[:200]}")


# what the owner may change from the owner page
EDITABLE = ("commission_pct", "market_fee_pct", "labour_per_quintal", "advance_pct", "overdue_days_limit")
_save_lock = None


def current():
    """The values in force now."""
    values = {k: seed.RULES[k] for k in EDITABLE}
    return {"values": values, "bounds": {k: BOUNDS[k] for k in EDITABLE}, "source": STATUS["source"],
            "version": STATUS["version"], "error": STATUS["error"],
            "editable": bool(os.getenv("RULES_DATA_STORE", "").strip())}


async def save(changes):
    """Check the owner's new values, write them into the record and use them at once.
    Raises ValueError for bad input; nothing is written unless every value passes."""
    global _save_lock
    data_store = os.getenv("RULES_DATA_STORE", "").strip()
    if not data_store:
        raise ValueError("no rules data store is configured")
    unknown = set(changes) - set(EDITABLE)
    if unknown or not changes:
        raise ValueError("send only: " + ", ".join(EDITABLE))
    if _save_lock is None:
        _save_lock = asyncio.Lock()
    async with _save_lock:
        record = validate(await asyncio.to_thread(fetch, data_store))   # start from what is stored now
        try:
            new = validate({**record, **changes, "version": int(record.get("version") or 0) + 1})
        except (TypeError, ValueError) as e:
            raise ValueError(str(e)) from None
        await asyncio.to_thread(write, data_store, new)
        apply(new)
        STATUS.update(source="data store", version=new["version"], error=None, checked=time.time())
    return current()
