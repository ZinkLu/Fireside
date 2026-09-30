"""存储底座：域仓储只依赖 Collection / Store 协议，不关心落在内存还是 SQLite。

ADR-0001 定的是"DAG 落库，不用 git 文件存储"；这里是它的落点。
规模假设是单人本地使用（一个世界几十幕、几千条消息），因此集合整体常驻内存、
写入时同步落盘——查询全部在进程内完成，SQLite 只负责"重启不丢"。
"""

from fireside_store.store import Collection, MemoryStore, SqliteStore, Store

__all__ = ["Collection", "MemoryStore", "SqliteStore", "Store"]
