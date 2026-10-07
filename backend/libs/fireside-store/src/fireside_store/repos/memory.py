"""已知事实的 FTS5/BM25 与 sqlite-vec KNN；候选集必须先通过领域可见性过滤。"""

from __future__ import annotations

import asyncio
import importlib
import logging
import math
import re
import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import closing
from typing import Protocol, cast

from fireside_kernel.ids import FactId
from fireside_kernel.text import normalize_statement
from sqlalchemy import func, literal_column, select, table, text

from fireside_store.entities.world import FactEntity
from fireside_store.orm.repository import BaseRepository

logger = logging.getLogger(__name__)
_WORDS = re.compile(r"[a-z0-9]{3,}|[㐀-鿿]+")


def fts_query(query: str) -> str:
    """trigram 至少三字；分词后按 OR 查询，用户文本始终为引号中的字面量。"""
    terms: list[str] = []
    for word in _WORDS.findall(normalize_statement(query)):
        if word.isascii():
            terms.append(word)
        else:
            terms.extend(word[i : i + 3] for i in range(len(word) - 2))
    # 重复词项不占查询名额；按首次出现顺序保留最多 128 个唯一词项。
    terms = list(dict.fromkeys(terms))[:128]
    return " OR ".join('"' + term + '"' for term in terms)


class _SqliteVec(Protocol):
    def load(self, connection: sqlite3.Connection) -> None: ...

    def serialize_float32(self, vector: Sequence[float]) -> bytes: ...


def _unit(vector: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector))
    if not norm or not math.isfinite(norm):
        raise ValueError("embedding vector must have finite nonzero length")
    return [x / norm for x in vector]


class SqlFactRetrievalIndex(BaseRepository):
    async def lexical_scores(self, query: str, fact_ids: Sequence[FactId], limit: int) -> Mapping[FactId, float]:
        match = fts_query(query)
        if not match or not fact_ids:
            return {}
        fts = table("facts_fts")
        score = -func.bm25(literal_column("facts_fts"))
        stmt = (
            select(FactEntity.id, score)
            .join(fts, literal_column("facts_fts.rowid") == literal_column("facts.rowid"))
            .where(text("facts_fts MATCH :query").bindparams(query=match), FactEntity.id.in_(fact_ids))
            .order_by(score.desc(), FactEntity.id)
            .limit(limit)
        )
        return {fact_id: float(value) for fact_id, value in await self._execute(stmt)}

    @staticmethod
    def _vector_scores(
        query: Sequence[float], vectors: Mapping[FactId, Sequence[float]], limit: int
    ) -> Mapping[FactId, float] | None:
        try:
            vec = cast(_SqliteVec, importlib.import_module("sqlite_vec"))
        except ImportError:
            logger.info("sqlite-vec extra unavailable; using cosine fallback")
            return None
        ids = sorted(vectors)
        if not ids or not query:
            return {}
        dimension = len(query)
        # 临时索引仅含本次候选；未知秘密无法占据 K 个名额，也不在磁盘留下视角副本。
        # 建表、装载、KNN 都在同一 worker 中，连接关闭即销毁派生索引。
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.enable_load_extension(True)
            try:
                vec.load(connection)
            finally:
                connection.enable_load_extension(False)
            connection.execute(
                "CREATE VIRTUAL TABLE temp.known_vectors USING vec0("
                f"embedding float[{dimension}] distance_metric=cosine)"
            )
            rows = []
            for rowid, fact_id in enumerate(ids, 1):
                vector = vectors[fact_id]
                if len(vector) != dimension:
                    raise ValueError("embedding dimensions do not match query")
                rows.append((rowid, vec.serialize_float32(_unit(vector))))
            connection.executemany("INSERT INTO known_vectors(rowid, embedding) VALUES (?, ?)", rows)
            results = connection.execute(
                "SELECT rowid, distance FROM known_vectors WHERE embedding MATCH ? AND k=? ORDER BY distance",
                (vec.serialize_float32(_unit(query)), min(limit, len(ids))),
            )
            return {ids[int(rowid) - 1]: 2.0 - float(distance) for rowid, distance in results}

    async def vector_scores(
        self, query: Sequence[float], vectors: Mapping[FactId, Sequence[float]], limit: int
    ) -> Mapping[FactId, float] | None:
        return await asyncio.to_thread(self._vector_scores, query, vectors, limit)
