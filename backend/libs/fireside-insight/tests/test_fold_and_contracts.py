"""AC-INS-09（折叠）、AC-INS-08（无评判字段）、T-INS-18（模板禁用词）、T-INS-P1、T-INS-15、架构测试。"""

from __future__ import annotations

import ast
import dataclasses
import random
import typing
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from fireside_kernel.triple import Triple
from fireside_world.domain.model import Fact, Provenance

import fireside_insight
from fireside_insight import (
    REMINDER_KINDS,
    Comparison,
    Diagnostics,
    FoldResult,
    NullModalRewriter,
    NullOocClassifier,
    Reminder,
    FoldService,
    Suspension,
)
from fireside_insight.domain.state import merge_equivalence, state_of, statement_class
from fireside_insight.domain.templates import all_sentences, load_templates

if TYPE_CHECKING:
    from conftest import PlayFactory


class FakeRewriter:
    rewritten = True

    def __init__(self) -> None:
        self.calls = 0

    async def to_conditionals(self, assertions: Sequence[str], condition: str, *, attribution) -> Sequence[str]:
        self.calls += 1
        return [f"若{condition}，则{a}" for a in assertions]


async def test_fold_four_branches(play_factory: PlayFactory) -> None:
    """T-INS-14：频次、单路径节点、边条件来自方向文本；改写器只调用一次。"""
    p = await play_factory()
    E = p.ents
    t3 = Triple(subject=E["张三"], predicate="located_in", object=E["酒馆"])

    async def act(
        stmt: str, *, branch: str | None = None, direction: str = "继续", structured: Triple | None = None
    ) -> str:
        a = await p.open_act(branch_id=branch, direction=direction)
        await p.narrate(a, "雾很大。")
        await p.act_fact(a, stmt, structured)
        await p.commit(a)
        return a

    a1 = await act("码头起了雾")
    a2 = await act("灯塔熄了")
    b = await p.branch_from(a2)
    c = await p.branch_from(a2)
    a3 = await act("张三在酒馆", direction="让张三去酒馆", structured=t3)
    d = await p.branch_from(a3)
    await act("钟敲了十二下")
    await act("张三出了城", branch=b, direction="让张三离开")
    await act("张三坐在城南酒馆里", branch=c, direction="让张三躲进酒馆", structured=t3)
    await act("酒馆起了火", branch=c)
    await act("渡船靠岸", branch=d)
    rw = FakeRewriter()
    cache = p.cache()
    async with p.env.read() as u:
        r = await (await p.env.load(FoldService)).fold(p.channel_id, [p.branch_id, b, c, d], rewriter=rw, cache=cache)
    assert rw.calls == 1
    freq = {n.id: n.frequency for n in r.nodes}
    acts_of = {n.id: {x.act_id for x in n.acts} for n in r.nodes}
    n1 = next(k for k, v in acts_of.items() if a1 in v)
    n3 = next(k for k, v in acts_of.items() if a3 in v)
    assert freq[n1] == 4 and freq[n3] == 3 and len(acts_of[n3]) == 2  # 正传第三幕与另一条线的第三幕对齐
    assert set(r.single_path_nodes) == {k for k, v in freq.items() if v == 1}
    assert len(r.single_path_nodes) == 4
    into3 = [e for e in r.edges if e.to_node == n3]
    assert len(into3) == 1 and into3[0].frequency == 3
    assert into3[0].condition and "让张三去酒馆" in into3[0].condition and "让张三躲进酒馆" in into3[0].condition
    node3 = next(n for n in r.nodes if n.id == n3)
    assert node3.conditionals and all(c.rewritten and c.text.startswith("若") for c in node3.conditionals)
    counts = {x.node_id: x.count for x in r.incoming_edge_counts}
    assert counts[n1] == 0 and counts[n3] == 1
    # 第二次命中观测缓存：不再改写
    async with p.env.read() as u:
        again = await (await p.env.load(FoldService)).fold(
            p.channel_id, [p.branch_id, b, c, d], rewriter=rw, cache=cache
        )
    assert rw.calls == 1 and again == r
    # Null 改写器：原样输出并标注未改写
    async with p.env.read() as u:
        r0 = await (await p.env.load(FoldService)).fold(
            p.channel_id,
            [p.branch_id, b, c, d],
            rewriter=NullModalRewriter(),
            config=fireside_insight.InsightConfig(fold_align_threshold=0.81),
        )
    assert all(not c.rewritten for n in r0.nodes for c in n.conditionals)


FORBIDDEN_FIELDS = {"score", "rating", "grade", "rank", "quality", "verdict", "judgement", "health"}


def _field_names(tp, seen=None):
    seen = seen if seen is not None else set()
    if tp in seen or not dataclasses.is_dataclass(tp):
        return set()
    seen.add(tp)
    names = set()
    hints = typing.get_type_hints(tp)
    for f in dataclasses.fields(tp):
        names.add(f.name)
        for arg in _walk(hints.get(f.name)):
            names |= _field_names(arg, seen)
    return names


def _walk(tp):
    if tp is None:
        return []
    out = [tp]
    for a in typing.get_args(tp):
        out += _walk(a)
    return out


def test_no_judgement_fields():
    """AC-INS-08 / V-8b。"""
    for tp in (Comparison, Diagnostics, Reminder, Suspension, FoldResult):
        names = _field_names(tp)
        assert names, tp
        bad = {n for n in names if any(w in n.lower() for w in FORBIDDEN_FIELDS)}
        assert not bad, (tp.__name__, bad)


GLOSSARY_FORBIDDEN = [
    "commit",
    "branch",
    "HEAD",
    "merge",
    "cherry-pick",
    "diff",
    "ref",
    "checkout",
    "channel",
    "sub-channel",
    "子channel",
    "instance",
    "实例",
    "hydrate",
    "hydration",
    "权限矩阵",
    "permission matrix",
    "fact",
    "归属层",
    "layer",
    "prompt",
    "token",
    "context",
    "LLM",
    "模型",
    "分数",
    "评分",
    "评级",
    "星级",
    "百分比质量",
    "score",
    "rating",
    "grade",
]


def test_templates_forbidden_words_and_coverage():
    """T-INS-18。"""
    for s in all_sentences():
        for w in GLOSSARY_FORBIDDEN:
            assert w.lower() not in s.lower(), (w, s)
    t = load_templates()
    sections = {
        "co_presence_relation": "co_presence",
        "suspended_item": "suspended_item",
        "open_thread": "open_thread",
        "related_history": "related_history",
    }
    for kind in REMINDER_KINDS:
        assert t[sections[kind]], kind


def _fact(i, structured=None, statement=None):
    return Fact(
        id=f"fct_{i:04d}",
        world_id="wld_x",
        layer="world",
        statement=statement or f"语句{i}",
        structured=structured,
        provenance=Provenance(kind="handwritten", author_role="driver"),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_state_diff_properties():
    """T-INS-P1：|SA Δ SB| 对称；SA == SB ⇒ 0；加入仅一侧的三元组使计数恰 +1。"""
    rng = random.Random(7)
    preds = ["owns", "knows", "hostile_to", "located_in", "status_is"]
    ents = [f"ent_{c}" for c in "abcdef"]
    for _ in range(60):
        pool = [
            _fact(i, Triple(subject=rng.choice(ents), predicate=rng.choice(preds), object=rng.choice(ents)))
            for i in range(rng.randint(0, 8))
        ]
        pool += [_fact(100 + i, statement=f"无结构{rng.randint(0, 5)}") for i in range(rng.randint(0, 3))]
        fa = [f for f in pool if rng.random() < 0.7]
        fb = [f for f in pool if rng.random() < 0.7]
        sa, sb = state_of(fa, []), state_of(fb, [])
        assert len(sa ^ sb) == len(sb ^ sa)
        assert len(state_of(fa, []) ^ state_of(list(fa), [])) == 0
        new = _fact(999, Triple(subject="ent_z", predicate="owns", object="ent_y"))
        assert len(state_of([*fa, new], []) ^ sb) == len(sa ^ sb) + 1


def test_embedding_merge_uses_only_given_vectors():
    """T-INS-15：缓存中相似度 0.95 的两条并为一类；缺失向量的语句回退哈希。"""
    s1, s2, s3 = "张三很怕水", "张三畏水", "李四爱喝酒"
    vec = {s1: [1.0, 0.0], s2: [0.95, 0.312]}
    classes = merge_equivalence([s1, s2, s3], vec, 0.9)
    assert classes[s1] == classes[s2]
    assert classes[s3] == statement_class(s3)


async def test_null_adapters() -> None:
    assert await NullOocClassifier().classify([]) == []
    assert list(await NullModalRewriter().to_conditionals(["甲"], "若")) == ["甲"]


PKG = Path(fireside_insight.__file__).parent


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text("utf-8"))
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            out.add(n.module)
    return out


def test_architecture_imports():
    """T-INS-A1：不 import llm / rehearsal / curation。"""
    for p in PKG.rglob("*.py"):
        for m in _imports(p):
            assert not m.startswith(("fireside_llm", "fireside_rehearsal", "fireside_curation", "fireside_store")), (
                p.name,
                m,
            )


def test_zero_model_paths_hold_no_model_ports():
    """T-INS-A2 / T-INS-05：compare / dead_facts / reminders 不引用 OocClassifier / ModalRewriter。"""
    for name in ("compare.py", "dead_facts.py", "reminders.py", "common.py"):
        src = (PKG / "application" / name).read_text("utf-8")
        for word in ("OocClassifier", "ModalRewriter", "Gateway", "classify", "to_conditionals"):
            assert word not in src, (name, word)
