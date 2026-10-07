"""事实 FTS：唯一词项预算不被重复前缀耗尽，SQL 排名始终限于已知候选。"""

import pytest
from fireside_kernel.ids import new_fact_id
from fireside_store.repos.memory import SqlFactRetrievalIndex, fts_query
from fireside_store.testing import make_env, seed
from fireside_world.application import WorldQueryService
from fireside_world.domain.model import Fact, Knowledge, Provenance


@pytest.mark.parametrize(
    "query,expected",
    [
        ("港口账册 " * 64 + "北门货单", '"港口账" OR "口账册" OR "北门货" OR "门货单"'),
        ("beacon " * 128 + "lighthouse", '"beacon" OR "lighthouse"'),
    ],
    ids=["cjk", "latin"],
)
def test_repeated_prefix_does_not_exhaust_unique_term_budget(query, expected):
    assert fts_query(query) == expected


@pytest.mark.parametrize("language", ["latin", "cjk"])
def test_only_first_128_unique_terms_are_kept_in_source_order(language):
    if language == "latin":
        terms = [f"term{i:03}" for i in range(140)]
        query = " ".join(terms)
    else:
        query = "".join(chr(0x4E00 + i) for i in range(142))
        terms = [query[i : i + 3] for i in range(140)]
    assert fts_query(query) == " OR ".join(f'"{term}"' for term in terms[:128])
    # 第 129 个词即使重复出现，也不能替换首次出现顺序里的前 128 项。
    assert fts_query(query + " " + terms[128]) == fts_query(query)


@pytest.mark.parametrize(
    "query,expected",
    [
        ("ＡＬＰＨＡ \"北门货单\" alpha 'BETA' OR x ab 12 123", '"alpha" OR "北门货" OR "门货单" OR "beta" OR "123"'),
        ('NEAR("北门货单", beacon) NOT (secret*)', '"near" OR "北门货" OR "门货单" OR "beacon" OR "not" OR "secret"'),
        ('"" * () OR x ab 12 港口', ""),
    ],
    ids=["mixed-normalization", "literal-operators", "no-trigrams"],
)
def test_mixed_text_quotes_and_fts_operators_remain_literal_terms(query, expected):
    assert fts_query(query) == expected


@pytest.mark.parametrize(
    "query",
    ["北门货单", '"北门货单" OR "secret"', "港口账册 " * 64 + "北门货单"],
    ids=["short", "quoted", "repeated-prefix"],
)
async def test_sqlite_filters_known_candidates_before_limit_with_tail_terms(tmp_path, query):
    env = await make_env(tmp_path)
    try:
        seeded = await seed(env)
        common = Fact(
            id=new_fact_id(),
            world_id=seeded.world_id,
            layer="world",
            statement="北门货单已在门房登记。" + "这是一段公开的普通背景说明。" * 20,
            provenance=Provenance(kind="handwritten", author_role="driver"),
            created_at=env.clock.now(),
        )
        secret = Fact(
            id=new_fact_id(),
            world_id=seeded.world_id,
            layer="world",
            statement="北门货单 secret",
            knowledge=Knowledge(scope="secret", known_by=(seeded.entity_ids["周衡"],)),
            provenance=Provenance(kind="handwritten", author_role="driver"),
            created_at=env.clock.now(),
        )
        async with env.write():
            await env.repos.facts.add(common)
            await env.repos.facts.add(secret)
        async with env.read():
            index = SqlFactRetrievalIndex()
            # 作者侧对照：短秘密条目确实比公开长条目排名高，不能先限 1 条再排除秘密。
            assert list(await index.lexical_scores(query, (common.id, secret.id), 1)) == [secret.id]
            known = await (await env.load(WorldQueryService)).facts_known_on_lineage(
                seeded.world_id, seeded.channel_id, [seeded.act_id], seeded.entity_ids["张三"]
            )
            allowed = [fact.id for fact in known]
            assert common.id in allowed and secret.id not in allowed
            assert list(await index.lexical_scores(query, allowed, 1)) == [common.id]
            assert await index.lexical_scores("secret", allowed, 1) == {}
            assert await index.lexical_scores(query, [], 1) == {}
            assert await index.lexical_scores('"" 港口', allowed, 1) == {}
    finally:
        await env.db.dispose()
