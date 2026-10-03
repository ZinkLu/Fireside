"""T-CLI-08：示例的 schema、entity_ref 解析、结构要求；数据文件随包分发。"""

from __future__ import annotations

import copy
from dataclasses import replace
from importlib import resources

import pytest
from fireside_export import validate_exchange
from fireside_kernel.errors import DomainError, NotFound
from fireside_samples import list_samples, load, structural_problems, validate


async def test_package_data_shipped():
    root = resources.files("fireside_samples") / "data" / "gray-harbor"
    for f in (
        "manifest.json",
        "world.exchange.json",
        "first_act.json",
        "prerecorded_run.json",
        "bench_directions.json",
    ):
        assert (root / f).is_file(), f


async def test_list_and_load():
    names = [m.name for m in await list_samples()]
    assert "gray-harbor" in names
    b = await load("gray-harbor")
    assert b.manifest.title == "灰港" and b.exchange["kind"] == "module"
    assert b.prerecorded_run and b.bench_directions
    with pytest.raises(NotFound):
        await load("nope")


@pytest.mark.parametrize("name", ["gray-harbor", "neon-afterlife"])
async def test_sample_is_valid(name):
    b = await load(name)
    assert validate(b, validate_exchange) == []
    assert validate_exchange(b.exchange) == []


async def test_structural_checks_detect_breakage():
    b = await load("gray-harbor")
    ex = copy.deepcopy(b.exchange)
    for f in ex["facts"]:
        if f["knowledge"]["scope"] == "secret":
            f["knowledge"] = {"scope": "common", "known_by": []}
            f["presentation"] = "boxed"
    act = b.first_act.act
    fa = b.first_act.model_copy(
        update={
            "act": act.model_copy(
                update={
                    "direction": act.direction.model_copy(update={"text": act.direction.text + "张三摸了摸黄铜钥匙。"}),
                    "scene": act.scene.model_copy(update={"place": "月球"}),
                }
            )
        }
    )
    probs = structural_problems(replace(b, exchange=ex, first_act=fa))
    assert any("秘密" in p for p in probs)
    assert any("物件" in p for p in probs)
    assert any("地点" in p for p in probs)
    bad = replace(b, first_act=fa.model_copy(update={"act": fa.act.model_copy(update={"present": ("ent_ghost",)})}))
    assert any("ent_ghost" in p for p in validate(bad))


@pytest.mark.parametrize("name", ["gray-harbor", "neon-afterlife"])
async def test_prerecorded_turn_outputs_shape(name):
    pr = (await load(name)).prerecorded_run
    assert pr is not None and pr.turns
    for t in pr.turns:
        assert t.output.speech or t.output.action  # 额外字段由 TurnOutput(extra="forbid") 拒绝
    assert pr.summary is not None
    assert {"achievement", "deviations", "candidates", "facts_invoked"} <= set(pr.summary)


async def test_wrong_shape_reports_import_invalid(monkeypatch, tmp_path):
    import fireside_samples as fs

    d = tmp_path / "data" / "odd"
    d.mkdir(parents=True)
    (d / "manifest.json").write_text('{"name": "odd", "title": "形状不对"}', encoding="utf-8")
    (d / "world.exchange.json").write_text('{"fireside_exchange": "1.1", "kind": "module"}', encoding="utf-8")
    (d / "first_act.json").write_text('{"channel": {"title": "x"}, "act": {}}', encoding="utf-8")
    monkeypatch.setattr(fs, "_builtin_root", lambda: tmp_path / "data")
    with pytest.raises(DomainError) as ei:
        await fs.load("odd")
    assert ei.value.code.value == "E_IMPORT_INVALID" and ei.value.details["file"] == "first_act.json"


async def test_corrupt_sample_reports_import_invalid(monkeypatch, tmp_path):
    import fireside_samples as fs

    d = tmp_path / "data" / "broken"
    d.mkdir(parents=True)
    (d / "manifest.json").write_text('{"name": "broken", "title": "坏的"}', encoding="utf-8")
    (d / "world.exchange.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(fs, "_builtin_root", lambda: tmp_path / "data")
    with pytest.raises(DomainError) as ei:
        await fs.load("broken")
    assert ei.value.code.value == "E_IMPORT_INVALID"
