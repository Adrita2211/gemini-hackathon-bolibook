"""Mirrors the in-memory store to Firestore, so the arhtiya agent sees the same data.

The voice server is the only writer. Memory stays the working copy; after every change we write
just the documents that differ. On startup the data is loaded back (or seeded if Firestore is empty).
"""
import itertools
import json

COLLECTIONS = ("lots", "buyers", "farmers", "slips", "approvals", "messages", "disputes")


def snapshot(store):
    """{(collection, doc_id): data} for everything we persist."""
    docs = {}
    for n, lot in store.lots.items():
        docs[("lots", str(n))] = dict(lot)
    for name, b in store.buyers.items():
        docs[("buyers", name)] = {"name": name, **b}
    for name, phone in store.farmers.items():
        docs[("farmers", name)] = {"name": name, "phone": phone, "payable": store.farmer_payable.get(name, 0)}
    for sid, s in store.slips.items():
        docs[("slips", sid)] = dict(s)
    for aid, a in store.approvals.items():
        docs[("approvals", aid)] = dict(a)
    for m in store.messages:
        docs[("messages", m["id"])] = dict(m)
    for did, d in store.disputes.items():
        docs[("disputes", did)] = dict(d)
    # deep copy, so later in-memory edits do not change what we think we wrote
    return {k: json.loads(json.dumps(v)) for k, v in docs.items()}


def _next_after(ids):
    nums = [int(i.split("-")[1]) for i in ids]
    return itertools.count(max(nums, default=0) + 1)


class FirestoreMirror:
    def __init__(self, project=None, client=None):
        if client is None:
            from google.cloud import firestore
            client = firestore.Client(project=project)
        self.db = client
        self.written = {}

    def load(self, store):
        """Fill the store from Firestore. Returns False if Firestore has no data yet."""
        data = {c: {d.id: d.to_dict() for d in self.db.collection(c).stream()} for c in COLLECTIONS}
        self.written = {(c, i): v for c, docs in data.items() for i, v in docs.items()}
        if not data["lots"] or not data["buyers"]:
            return False
        store.lots = {int(i): v for i, v in data["lots"].items()}
        store.buyers = {n: {k: v for k, v in b.items() if k != "name"} for n, b in data["buyers"].items()}
        store.farmers = {n: f.get("phone") for n, f in data["farmers"].items()}
        store.farmer_payable = {n: f.get("payable", 0) for n, f in data["farmers"].items()}
        store.slips = dict(sorted(data["slips"].items()))
        store.approvals = data["approvals"]
        for a in store.approvals.values():
            if a["status"] == "pending":   # whoever was waiting for it is gone
                a["status"] = "expired"
        store.messages = [v for _, v in sorted(data["messages"].items())]
        store.disputes = dict(sorted(data["disputes"].items()))
        store._slip_seq = _next_after(store.slips)
        store._approval_seq = _next_after(store.approvals)
        store._msg_seq = _next_after(data["messages"])
        return True

    def changes(self, store):
        now = snapshot(store)
        upserts = {k: v for k, v in now.items() if self.written.get(k) != v}
        deletes = [k for k in self.written if k not in now]
        return now, upserts, deletes

    def write(self, upserts, deletes):
        ops = [("set", k, v) for k, v in upserts.items()] + [("del", k, None) for k in deletes]
        for i in range(0, len(ops), 400):   # Firestore batches are capped at 500
            batch = self.db.batch()
            for op, (col, doc_id), value in ops[i:i + 400]:
                ref = self.db.collection(col).document(doc_id)
                batch.set(ref, value) if op == "set" else batch.delete(ref)
            batch.commit()
