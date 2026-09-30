from pydantic import BaseModel

from fireside_store import MemoryStore, SqliteStore


class Item(BaseModel):
    id: str
    value: int = 0


def test_memory_collection_roundtrip():
    items = MemoryStore().collection("items", Item)
    items.put(Item(id="a", value=1))
    items.put(Item(id="b", value=2))
    items.put(Item(id="a", value=3))
    assert [i.value for i in items.values()] == [3, 2]
    items.delete_where(lambda i: i.value == 2)
    assert [i.id for i in items] == ["a"]


def test_sqlite_survives_reopen_and_keeps_order(tmp_path):
    path = tmp_path / "db.sqlite"
    store = SqliteStore(path)
    items = store.collection("items", Item)
    items.put(Item(id="a", value=1))
    items.put(Item(id="b", value=2))
    items.put(Item(id="a", value=3))  # upsert 不改变顺序
    items.put(Item(id="c", value=4))
    items.delete("c")
    store.close()

    reopened = SqliteStore(path).collection("items", Item)
    assert [(i.id, i.value) for i in reopened.values()] == [("a", 3), ("b", 2)]
