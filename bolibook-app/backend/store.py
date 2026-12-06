"""In-memory store. Same interface can later be backed by Firestore."""
import asyncio
import copy
import itertools
import time

from . import seed


class Store:
    def __init__(self):
        self.mirror = None          # FirestoreMirror when DATA_BACKEND=firestore
        self.last_save_error = None
        self._save_lock = None
        self.reset()

    async def save(self):
        """Persist changes, if a mirror is attached. Never raises: a sale must not fail on a sync error."""
        if self.mirror is None:
            return
        if self._save_lock is None:
            self._save_lock = asyncio.Lock()
        async with self._save_lock:
            try:
                now, upserts, deletes = self.mirror.changes(self)
                if upserts or deletes:
                    await asyncio.to_thread(self.mirror.write, upserts, deletes)
                    self.mirror.written = now
                self.last_save_error = None
            except Exception as e:  # retried on the next change, because `written` is unchanged
                self.last_save_error = f"{type(e).__name__}: {e}"
                print("Firestore save failed:", self.last_save_error)

    def reset(self):
        for ev in getattr(self, "_events", {}).values():   # release voice sessions waiting for the owner
            ev.set()
        self.lots = copy.deepcopy(seed.LOTS)
        self.buyers = copy.deepcopy(seed.BUYERS)
        self.farmers = copy.deepcopy(seed.FARMERS)
        self.farmer_payable = {name: 0 for name in seed.FARMERS}
        self.slips = {}
        self.approvals = {}
        self.messages = []
        self.disputes = {}
        self.audit = []
        self._slip_seq = itertools.count(1)
        self._approval_seq = itertools.count(1)
        self._msg_seq = itertools.count(1)
        self._events = {}  # approval id -> asyncio.Event

    # ---- ids ----
    def next_slip_id(self):
        return f"S-{next(self._slip_seq):04d}"

    def next_approval_id(self):
        return f"A-{next(self._approval_seq):03d}"

    def next_msg_id(self):
        return f"M-{next(self._msg_seq):03d}"

    # ---- audit ----
    def log(self, kind, **data):
        self.audit.append({"t": time.time(), "kind": kind, **data})

    # ---- approvals ----
    def create_approval(self, data):
        for old_id, old in self.approvals.items():
            if old["lot"] == data.get("lot") and old["status"] == "pending":
                old["status"] = "replaced"
                if old_id in self._events:
                    self._events[old_id].set()
        aid = self.next_approval_id()
        rec = {"id": aid, "status": "pending", "created": time.time(), **data}
        self.approvals[aid] = rec
        self._events[aid] = asyncio.Event()
        return rec

    def decide_approval(self, aid, decision):
        """decision: approve | approve_advance | reject"""
        rec = self.approvals.get(aid)
        if rec is None:
            raise KeyError(aid)
        if rec["status"] != "pending":
            return rec
        rec["status"] = {"approve": "approved", "approve_advance": "approved_advance", "reject": "rejected"}[decision]
        rec["decided"] = time.time()
        ev = self._events.get(aid)
        if ev:
            ev.set()
        self.log("approval_decided", approval=aid, status=rec["status"])
        return rec

    async def wait_approval(self, aid, timeout):
        ev = self._events[aid]
        try:
            await asyncio.wait_for(ev.wait(), timeout)
        except asyncio.TimeoutError:
            pass
        return self.approvals.get(aid, {"id": aid, "status": "cleared"})

    # ---- summary for the owner view ----
    def summary(self):
        slips = list(self.slips.values())
        overdue = [
            {"buyer": n, "overdue_amount": b["overdue_amount"], "overdue_days": b["overdue_days"]}
            for n, b in self.buyers.items()
            if b["overdue_days"] > seed.RULES["overdue_days_limit"]
        ]
        return {
            "lots_today": len(slips),
            "commission_today": round(sum(s["commission"] for s in slips), 2),
            "sales_today": round(sum(s["gross"] for s in slips), 2),
            "overdue_buyers": sorted(overdue, key=lambda x: -x["overdue_amount"]),
            "overdue_total": sum(o["overdue_amount"] for o in overdue),
            "open_disputes": sum(1 for d in self.disputes.values() if d["status"] == "open"),
            "pending_approvals": sum(1 for a in self.approvals.values() if a["status"] == "pending"),
        }


store = Store()
