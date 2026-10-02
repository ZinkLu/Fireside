"""各上下文的仓储实现。约定：类构造签名 ``Cls(conn: sqlite3.Connection, uow)``；不自己开 / 提交事务。"""
