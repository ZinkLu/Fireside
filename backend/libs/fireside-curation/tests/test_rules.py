"""T-CUR-01 / T-CUR-05 / T-CUR-06 / T-CUR-P1：纯函数。"""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from fireside_curation import (
    CandidateRejected,
    author_role_of,
    default_knowledge,
    default_known_by,
    default_layer,
    single_valued_contradictions,
    structural_conflicts,
)
from fireside_kernel.triple import Triple
from fireside_world.domain.model import Fact, Provenance


def ev(kind, audience=()):
    return SimpleNamespace(author=SimpleNamespace(kind=kind), audience_seat_ids=tuple(audience))


def fact(i, s, p, o):
    return Fact(
        id=f"fct_{i}",
        world_id="wld_1",
        layer="world",
        statement="x",
        structured=Triple(subject=s, predicate=p, object=o),
        provenance=Provenance(kind="handwritten", author_role="driver"),
        created_at=datetime.now(UTC),
    )


def cand(i, s, p, o):
    return SimpleNamespace(id=f"cnd_{i}", structured=Triple(subject=s, predicate=p, object=o))


def test_author_role_and_default_layer():
    assert author_role_of([ev("driver")]) == "driver"
    assert author_role_of([ev("driver"), ev("system")]) == "driver"
    assert author_role_of([ev("seat")]) == "seat"
    assert author_role_of([ev("seat"), ev("driver")]) == "seat"  # 混合 → 保守
    assert author_role_of(["importer"]) == "importer"
    with pytest.raises(CandidateRejected):
        author_role_of([ev("system")])
    with pytest.raises(CandidateRejected):
        author_role_of([])
    assert default_layer("driver") == "world"
    assert default_layer("importer") == "world"
    assert default_layer("seat") == "channel"


def test_default_known_by_drops_driver_and_unknown():
    m = {"seat_a": "ent_a", "seat_b": "ent_b", "seat_drv": None}
    evs = [ev("seat", ["seat_a", "seat_drv"]), ev("seat", ["seat_b", "seat_x"])]
    assert default_known_by(evs, m) == ("ent_a", "ent_b")


def test_default_knowledge_table():
    k, p = default_knowledge("world", "driver", ["ent_a"])
    assert k.scope == "common" and p == "boxed"
    k, p = default_knowledge("world", "seat", ["ent_a"])
    assert k.scope == "secret" and k.known_by == ("ent_a",) and p == "gm_notes"
    k, p = default_knowledge("channel", "driver", ["ent_a"])
    assert k.scope == "secret" and p == "gm_notes"


def test_structural_conflict_and_duplicate():
    eff = [fact(1, "ent_li", "located_in", "ent_fog"), fact(2, "ent_zh", "owns", "ent_key")]
    hits, dups = structural_conflicts(
        [
            cand(1, "ent_li", "located_in", "ent_out"),
            cand(2, "ent_zh", "owns", "ent_key"),
            cand(3, "ent_li", "located_in", "ent_fog"),
            cand(4, "ent_zh", "owns", "ent_coin"),
        ],
        eff,
    )
    assert [(h.candidate_id, h.existing_fact_id) for h in hits] == [("cnd_1", "fct_1")]
    assert dups == {"cnd_2": "fct_2", "cnd_3": "fct_1"}


def test_literal_objects_normalized():
    eff = [fact(1, "ent_li", "status_is", {"literal": "已死"})]
    hits, dups = structural_conflicts([cand(1, "ent_li", "status_is", {"literal": " 已死 "})], eff)
    assert not hits and dups == {"cnd_1": "fct_1"}


def test_single_valued_contradictions_within_batch():
    pairs = single_valued_contradictions(
        [
            cand(1, "ent_li", "located_in", "ent_a"),
            cand(2, "ent_li", "located_in", "ent_b"),
            cand(3, "ent_li", "located_in", "ent_a"),
            cand(4, "ent_li", "owns", "ent_b"),
        ]
    )
    assert ("cnd_1", "cnd_2") in pairs and ("cnd_2", "cnd_3") in pairs and len(pairs) == 2


def test_property_structural_conflicts_random():
    """T-CUR-P1（无 hypothesis 依赖的随机版）：每条冲突同 (s,p)、不同 object；无遗漏。"""
    rng = random.Random(7)
    ents = [f"ent_{i}" for i in range(4)]
    preds = ["located_in", "status_is", "owns"]
    for _ in range(200):
        eff = [fact(i, rng.choice(ents), rng.choice(preds), rng.choice(ents)) for i in range(rng.randint(0, 6))]
        cs = [cand(i, rng.choice(ents), rng.choice(preds), rng.choice(ents)) for i in range(rng.randint(0, 6))]
        hits, dups = structural_conflicts(cs, eff)
        byid_f = {f.id: f for f in eff}
        byid_c = {c.id: c for c in cs}
        for h in hits:
            f, c = byid_f[h.existing_fact_id].structured, byid_c[h.candidate_id].structured
            assert (f.subject, f.predicate) == (c.subject, c.predicate) and f.object_key() != c.object_key()
        exact = {f.structured.key() for f in eff}
        for c in cs:
            if c.structured.key() in exact:
                continue
            for f in eff:
                if (
                    f.structured.predicate in ("located_in", "status_is")
                    and (f.structured.subject, f.structured.predicate) == (c.structured.subject, c.structured.predicate)
                    and f.structured.object_key() != c.structured.object_key()
                ):
                    assert any(h.candidate_id == c.id and h.existing_fact_id == f.id for h in hits)


def test_status_is_conflicts_only_within_same_aspect():
    """status_is 的 qualifier 是状态维度：不同维度可以并存，同维度不同值才冲突；located_in 不受 qualifier 影响。"""

    def st(i, obj, aspect):
        return SimpleNamespace(
            id=f"cnd_{i}",
            structured=Triple(subject="ent_a", predicate="status_is", object={"literal": obj}, qualifier=aspect),
        )

    existing = fact(1, "ent_a", "status_is", {"literal": "欠债"})
    existing = replace(existing, structured=replace(existing.structured, qualifier="债务"))
    hits, _ = structural_conflicts([st(1, "已注销", "账号"), st(2, "已清偿", "债务")], [existing])
    assert [(h.candidate_id, h.existing_fact_id) for h in hits] == [("cnd_2", "fct_1")]
    pairs = single_valued_contradictions([st(3, "已注销", "账号"), st(4, "在用", "账号"), st(5, "健康", "身体")])
    assert pairs == [("cnd_3", "cnd_4")]
    loc = fact(9, "ent_a", "located_in", "ent_x")
    loc = replace(loc, structured=replace(loc.structured, qualifier="暂时"))
    hits, _ = structural_conflicts([cand(9, "ent_a", "located_in", "ent_y")], [loc])
    assert len(hits) == 1
