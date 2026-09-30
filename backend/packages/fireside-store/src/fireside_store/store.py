"""Collection：按 id 存取同一种 pydantic 模型；Store：按名字发放集合。

两种实现的读路径完全相同（进程内 dict，保持插入顺序）；SqliteStore 额外在每次
写入时同步落盘，启动时整表载回。更新用 upsert 保留 rowid，因此重启后的顺序
与写入顺序一致（列表的"最后一个"、分支的排列都依赖这一点）。
"""

import sqlite3
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel


class Collection[T: BaseModel](Protocol):
    def get(self, id: str) -> T | None: ...
    def put(self, item: T) -> None:
        """插入或整体替换（按 item.id）。"""
        ...

    def delete(self, id: str) -> None: ...
    def delete_where(self, predicate: Callable[[T], bool]) -> None: ...
    def values(self) -> list[T]:
        """按首次写入的顺序返回全部条目。"""
        ...

    def __iter__(self) -> Iterator[T]: ...


class Store(Protocol):
    def collection[T: BaseModel](self, name: str, model: type[T]) -> Collection[T]: ...


class _MemoryCollection[T: BaseModel]:
    def __init__(self) -> None:
        self._items: dict[str, T] = {}

    def get(self, id: str) -> T | None:
        return self._items.get(id)

    def put(self, item: T) -> None:
        self._items[item.id] = item  # type: ignore[attr-defined]

    def delete(self, id: str) -> None:
        self._items.pop(id, None)

    def delete_where(self, predicate: Callable[[T], bool]) -> None:
        for key in [k for k, v in self._items.items() if predicate(v)]:
            del self._items[key]

    def values(self) -> list[T]:
        return list(self._items.values())

    def __iter__(self) -> Iterator[T]:
        return iter(self.values())


class MemoryStore:
    """测试与一次性运行用。进程退出即失。"""

    def __init__(self) -> None:
        self._collections: dict[str, _MemoryCollection] = {}

    def collection[T: BaseModel](self, name: str, model: type[T]) -> Collection[T]:
        if name not in self._collections:
            self._collections[name] = _MemoryCollection()
        return self._collections[name]


class _SqliteCollection[T: BaseModel](_MemoryCollection[T]):
    def __init__(self, store: "SqliteStore", table: str, model: type[T]) -> None:
        super().__init__()
        self._store = store
        self._table = table
        with store.lock:
            store.conn.execute(f'CREATE TABLE IF NOT EXISTS "{table}" (id TEXT PRIMARY KEY, data TEXT NOT NULL)')
            rows = store.conn.execute(f'SELECT data FROM "{table}" ORDER BY rowid').fetchall()  # noqa: S608
        for (data,) in rows:
            item = model.model_validate_json(data)
            self._items[item.id] = item  # type: ignore[attr-defined]

    def put(self, item: T) -> None:
        super().put(item)
        self._store.execute(
            f'INSERT INTO "{self._table}" (id, data) VALUES (?, ?) '  # noqa: S608
            "ON CONFLICT(id) DO UPDATE SET data = excluded.data",
            (item.id, item.model_dump_json()),  # type: ignore[attr-defined]
        )

    def delete(self, id: str) -> None:
        super().delete(id)
        self._store.execute(f'DELETE FROM "{self._table}" WHERE id = ?', (id,))  # noqa: S608

    def delete_where(self, predicate: Callable[[T], bool]) -> None:
        doomed = [k for k, v in self._items.items() if predicate(v)]
        for key in doomed:
            self.delete(key)


class SqliteStore:
    """单文件 SQLite。每条写入立即提交：单人本地使用，吞吐不是问题，"不丢"才是。"""

    def __init__(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.lock = threading.Lock()
        self._collections: dict[str, _SqliteCollection] = {}

    def execute(self, sql: str, params: tuple = ()) -> None:
        with self.lock:
            self.conn.execute(sql, params)
            self.conn.commit()

    def collection[T: BaseModel](self, name: str, model: type[T]) -> Collection[T]:
        if name not in self._collections:
            self._collections[name] = _SqliteCollection(self, name, model)
        return self._collections[name]

    def close(self) -> None:
        with self.lock:
            self.conn.close()
