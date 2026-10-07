"""可见候选先过滤再排名；5000 条设定的完整 hydrate（包括装表、缓存、过滤）规模回归。"""

import math
import resource
import sys
import time
import tracemalloc

import pytest
from fireside_kernel.ids import new_fact_id
from fireside_kernel.text import statement_hash
from fireside_memory import MemoryConfig
from fireside_store.entities.world import FactEntity
from fireside_store.repos.memory import SqlFactRetrievalIndex
from fireside_world.domain.model import Fact, Knowledge, Provenance
from sqlalchemy.dialects.sqlite import insert


async def test_fts_bm25_applies_candidate_filter_before_limit(env):
    from fireside_store.testing import seed

    story = await seed(env)
    index = SqlFactRetrievalIndex()
    facts = await env.repos.facts.by_world(story.world_id)
    common = [f.id for f in facts if f.knowledge.scope == "common"]
    # 只允许公共事实；即使查询精确指向秘密，秘密也不能占据第一个名额。
    assert await index.lexical_scores("签字人之一", common, 1) == {}
    matches = await index.lexical_scores("雾郡周衡李四是宿敌", common, 1)
    assert len(matches) == 1 and set(matches) <= set(common)


async def test_native_knn_has_only_pre_filtered_candidates():
    pytest.importorskip("sqlite_vec")
    index = SqlFactRetrievalIndex()
    scores = await index.vector_scores([1.0, 0.0], {"known_a": [0.8, 0.2], "known_b": [0.0, 1.0]}, 1)
    assert list(scores) == ["known_a"]
    assert math.isclose(scores["known_a"], 1 + 0.8 / math.sqrt(0.68), abs_tol=1e-6)
    # 加入另一个完全不同的已知集，不会复用上一个视角的表。
    assert set(await index.vector_scores([1.0, 0.0], {"other_seat": [1.0, 0.0]}, 10)) == {"other_seat"}


@pytest.mark.parametrize("retrieval", ["lexical", "embedding"])
async def test_5000_fact_hydration_retrieval_is_bounded_and_private(story_factory, helpers, retrieval, record_property):
    if retrieval == "embedding":
        pytest.importorskip("sqlite_vec")
    story = await story_factory(["张三", "李四"])
    act = await story.open_act()
    await story.say(act, "张三", "lighthouse beacon route")
    facts = []
    for i in range(5000):
        facts.append(
            Fact(
                id=new_fact_id(),
                world_id=story.world_id,
                layer="world",
                statement="lighthouse beacon route" if i == 4999 else f"记录{i}只包含普通港口设定与值{i}",
                provenance=Provenance(kind="handwritten", author_role="driver"),
                created_at=story.env.clock.now(),
            )
        )
    secret = Fact(
        id=new_fact_id(),
        world_id=story.world_id,
        layer="world",
        statement="lighthouse beacon route PRIVATE_SENTINEL",
        knowledge=Knowledge(scope="secret", known_by=(story.ents["李四"],)),
        provenance=Provenance(kind="handwritten", author_role="driver"),
        created_at=story.env.clock.now(),
    )
    async with story.env.write():
        # 正式测试批量种子：ORM 列转换与真实 FTS 触发器均参与。
        for start in range(0, len(facts), 500):
            await story.repos.facts._execute(
                insert(FactEntity),
                [
                    story.repos.facts._columns(
                        FactEntity,
                        **{
                            key: getattr(row, key)
                            for key in (
                                "id",
                                "world_id",
                                "layer",
                                "statement",
                                "statement_hash",
                                "knowledge_scope",
                                "presentation",
                                "prov_kind",
                                "prov_author_role",
                                "created_at",
                                "structured",
                                "tags",
                            )
                        },
                    )
                    for row in [
                        FactEntity.from_domain(f, statement_hash=statement_hash(f.statement))
                        for f in facts[start : start + 500]
                    ]
                ],
            )
        await story.repos.facts.add(secret)

    class Embedder:
        calls = 0
        observed = []

        def model_for(self, attribution):
            return "test-128"

        async def embed(self, texts, attribution):
            self.calls += 1
            self.observed.extend(texts)
            return [[1.0, 0.0] + [0.0] * 126 if "lighthouse" in t else [0.0, 1.0] + [0.0] * 126 for t in texts]

    embedder = Embedder()
    doubles = helpers.Doubles()
    service = await helpers.build_service(
        story.env,
        config=MemoryConfig(retrieval=retrieval, retrieval_top_k=64),
        distiller=doubles.distiller,
        monologuer=doubles.monologuer,
        compactor=doubles.compactor,
        token_counter=helpers.CharCounter(),
        embedder=embedder,
    )
    rss_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    tracemalloc.start()
    started = time.perf_counter()
    context = await service.hydrate(story.seats["张三"], act, None, helpers.BIG, helpers.ATTR)
    cold_s = time.perf_counter() - started
    _, peak_python = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    started = time.perf_counter()
    warm = await service.hydrate(story.seats["张三"], act, None, helpers.BIG, helpers.ATTR)
    warm_s = time.perf_counter() - started
    rss_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_unit = 1 if sys.platform == "darwin" else 1024
    record_property("candidate_facts", 5000)
    record_property("cold_hydration_s", cold_s)
    record_property("warm_hydration_s", warm_s)
    record_property("python_peak_bytes", peak_python)
    record_property("rss_high_water_growth_bytes", max(0, rss_after - rss_before) * rss_unit)
    assert context.known_facts[0].statement == "lighthouse beacon route"
    assert "PRIVATE_SENTINEL" not in context.as_text()
    assert secret.id not in {f.id for f in context.known_facts}
    assert context.as_text() == warm.as_text()
    assert cold_s < 10.0 and warm_s < 5.0  # 完整离线路径预算；不是只量 SELECT
    assert peak_python < 128 * 1024 * 1024
    if retrieval == "embedding":
        assert embedder.calls == 1 and warm.meta.llm_calls == 0
        assert not any("PRIVATE_SENTINEL" in text for text in embedder.observed)
        assert warm.meta.cache_hits == 5001
