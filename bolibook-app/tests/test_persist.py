import asyncio

from backend import tools
from backend.persist import FirestoreMirror
from backend.store import Store, store


class FakeDB:
    """Just enough of the Firestore client for the mirror."""
    def __init__(self):
        self.data = {}

    def collection(self, name):
        db = self

        class Col:
            def stream(self):
                return [type("D", (), {"id": i, "to_dict": lambda s, v=v: dict(v)})()
                        for i, v in db.data.get(name, {}).items()]

            def document(self, i):
                return (name, i)
        return Col()

    def batch(self):
        db, ops = self, []

        class Batch:
            def set(self, ref, value): ops.append(("set", ref, value))
            def delete(self, ref): ops.append(("del", ref, None))

            def commit(self):
                for op, (c, i), v in ops:
                    if op == "set":
                        db.data.setdefault(c, {})[i] = v
                    else:
                        db.data.get(c, {}).pop(i, None)
        return Batch()


def test_seed_sale_reload_and_reset():
    db = FakeDB()
    store.reset()
    store.mirror = FirestoreMirror(client=db)
    try:
        async def scenario():
            assert store.mirror.load(store) is False
            await store.save()
            assert len(db.data["lots"]) == 20 and len(db.data["buyers"]) == 6
            st = tools.new_state()
            tools.check_rules(st, 14, "Singh Brothers", 4000, 42)
            tools.check_buyer_credit(st)
            tools.book_sale(st, 14, confirmed_by_clerk=True)
            tools.update_ledger(st)
            tools.notify_farmer(st)
            await store.save()
            assert db.data["lots"]["14"]["status"] == "sold"
            assert db.data["buyers"]["Singh Brothers"]["outstanding"] == 269680
            assert list(db.data["slips"]) == ["S-0001"] and list(db.data["messages"]) == ["M-001"]
            assert store.last_save_error is None

            fresh = Store()                       # a restarted server
            assert FirestoreMirror(client=db).load(fresh) is True
            assert fresh.lots[14]["status"] == "sold" and fresh.next_slip_id() == "S-0002"

            store.reset()                         # "Reset demo" must clear Firestore too
            await store.save()
            assert not db.data["slips"] and db.data["lots"]["14"]["status"] == "unsold"
        asyncio.run(scenario())
    finally:
        store.mirror = None
        store.reset()
