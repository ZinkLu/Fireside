"""T-ADJ-01/02/03/08/09/10/14：引擎、措辞、登记表（单元）。"""

from __future__ import annotations

import dataclasses
import pathlib
import re

import pytest

import fireside_adjudication as adj
from fireside_adjudication.application import registry as reg_mod
from fireside_kernel.errors import DomainError, ErrorCode


class FixedRng:
    def __init__(self, *values):
        self.values = list(values)

    def roll(self, sides):
        return self.values.pop(0)


def req(**kw):
    base = {"actor_seat_id": "seat_1", "skill": "说服", "intent": "说服守卫放行"}
    return adj.CheckRequest(**{**base, **kw})


def test_seeded_rng_reproducible_and_covers_range():
    e = adj.GenericD20Engine()
    r1 = e.resolve(req(), {}, adj.SeededRng(42))
    r2 = e.resolve(req(), {}, adj.SeededRng(42))
    assert r1 == r2
    rng = adj.SeededRng(7)
    seen = {rng.roll(20) for _ in range(10_000)}
    assert seen == set(range(1, 21))
    assert adj.seed_for("run_1", 3) == adj.seed_for("run_1", 3) != adj.seed_for("run_1", 4)


def test_generic_d20_math():
    e = adj.GenericD20Engine()
    sheet = {"skills": {"说服": 3}}
    r = e.resolve(req(difficulty="hard", modifiers=(adj.Modifier(label="守卫已醉", value=2),)), sheet, FixedRng(12))
    assert (r.roll, r.total, r.success, r.margin) == (12, 17, False, -3)
    assert r.breakdown.difficulty_label == "hard" and r.breakdown.difficulty == 20 and r.breakdown.critical == "none"
    r = e.resolve(req(difficulty="hard"), {}, FixedRng(20))
    assert r.success and r.total < 25 and r.breakdown.critical == "success"
    r = e.resolve(req(difficulty=1), {"skills": {"说服": 10}}, FixedRng(1))
    assert not r.success and r.breakdown.critical == "failure"


def test_missing_sheet_and_difficulty_table():
    e = adj.GenericD20Engine()
    r = e.resolve(req(), {}, FixedRng(10))
    assert r.breakdown.skill_modifier == 0 and not r.breakdown.skill_known
    assert r.breakdown.difficulty == 15 and r.breakdown.difficulty_defaulted
    assert e.resolve(req(difficulty="easy"), {}, FixedRng(10)).breakdown.difficulty == 10
    assert e.resolve(req(difficulty="medium"), {}, FixedRng(10)).breakdown.difficulty == 15
    assert e.resolve(req(), {"attributes": {"说服": 4}}, FixedRng(10)).breakdown.skill_modifier == 4
    for bad in (-1, 101, "impossible"):
        with pytest.raises(DomainError) as ei:
            e.resolve(req(difficulty=bad), {}, FixedRng(10))
        assert ei.value.code == ErrorCode.E_VALIDATION


def _result(total, dc, roll=10, crit="none"):
    return adj.CheckResult(
        roll=roll,
        total=total,
        success=(total >= dc or crit == "success") and crit != "failure",
        margin=total - dc,
        breakdown=adj.Breakdown(engine="generic-d20", difficulty=dc, critical=crit),
    )


def test_phrase_result_three_reveals():
    r = _result(17, 15)
    s = adj.phrase_result("张三", "说服守卫放行", r, "outcome_only")
    assert not re.search(r"\d", s) and "成功" in s
    assert "险胜" in adj.phrase_result("张三", "说服守卫放行", _result(16, 15), "margin_band")
    assert "惜败" in adj.phrase_result("张三", "说服守卫放行", _result(14, 15), "margin_band")
    assert "大获成功" in adj.phrase_result("张三", "x", _result(25, 15), "margin_band")
    assert "一败涂地" in adj.phrase_result("张三", "x", _result(4, 15), "margin_band")
    assert "成功" == adj.margin_band(_result(20, 15))
    assert "奇迹般地" in adj.phrase_result("张三", "x", _result(10, 15, roll=20, crit="success"), "margin_band")
    assert "彻底地" in adj.phrase_result("张三", "x", _result(22, 15, roll=1, crit="failure"), "margin_band")
    n = adj.phrase_result("张三", "说服守卫", r, "numbers")
    assert "17" in n and "15" in n
    manual = adj.ManualEngine.result(True)
    assert not re.search(r"\d", adj.phrase_result("张三", "x", manual, "numbers"))
    with pytest.raises(DomainError):
        adj.phrase_result("张三", "x", r, "loud")


EVALUATIVE = re.compile(r"score|rating|grade|rank|quality|balance|fair", re.I)


def test_no_evaluative_fields_or_words():
    for cls in (adj.CheckResult, adj.Breakdown, adj.Adjudication, adj.CheckRequest):
        for f in dataclasses.fields(cls):
            assert not EVALUATIVE.search(f.name), (cls, f.name)
    tpl = (pathlib.Path(adj.__file__).parent / "templates/zh-CN/adjudication.toml").read_text("utf-8")
    body = "\n".join(line for line in tpl.splitlines() if not line.startswith("#"))
    for w in ("合理", "太难", "太简单", "公平", "评分", "分数"):
        assert w not in body


def test_no_mode_enum_in_package():
    """T-ADJ-08：包内不引用写法预设，只读 matrix.adjudication。"""
    root = pathlib.Path(adj.__file__).parent
    for p in root.rglob("*.py"):
        text = p.read_text("utf-8")
        assert "preset" not in text and "screenwriter" not in text and "trpg" not in text, p


def test_registry_unknown_and_entry_point(monkeypatch):
    class Coin:
        name = "coin"

        def resolve(self, request, sheet, rng):
            roll = rng.roll(2)
            return adj.CheckResult(
                roll=roll,
                total=roll,
                success=roll == 2,
                margin=roll - 2,
                breakdown=adj.Breakdown(engine="coin", dice="1d2", difficulty=2),
            )

        def skills(self, sheet):
            return []

    class EP:
        name = "coin"
        value = "tests:Coin"

        def load(self):
            return Coin

    monkeypatch.setattr(
        reg_mod.metadata, "entry_points", lambda group: [EP()] if group == reg_mod.ENTRY_POINT_GROUP else []
    )
    r = adj.EngineRegistry()
    assert isinstance(r.get("coin"), Coin)
    assert "generic-d20" in r.names() and "coin" in r.names()
    with pytest.raises(DomainError) as ei:
        r.get("nope")
    assert ei.value.code == ErrorCode.E_VALIDATION
    assert adj.EngineRegistry(load_entry_points=False).names() == ["generic-d20"]
