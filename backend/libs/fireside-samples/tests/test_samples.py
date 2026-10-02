"""T-CLI-08：示例的 schema、entity_ref 解析、结构要求；数据文件随包分发。"""

from __future__ import annotations

import copy
from dataclasses import replace
from importlib import resources

import pytest
from fireside_export import validate_exchange
from fireside_kernel.errors import DomainError, NotFound
from fireside_samples import list_samples, load, structural_problems, validate


def test_package_data_shipped():
    root = resources.files("fireside_samples") / "data" / "gray-harbor"
    for f in (
        "manifest.json",
        "world.exchange.json",
        "first_act.json",
        "prerecorded_run.json",
        "bench_directions.json",
    ):
        assert (root / f).is_file(), f


def test_list_and_load():
    names = [m.name for m in list_samples()]
    assert "gray-harbor" in names
    b = load("gray-harbor")
    assert b.manifest.title == "灰港" and b.exchange["kind"] == "module"
    assert b.prerecorded_run and b.bench_directions
    with pytest.raises(NotFound):
        load("nope")


def test_sample_is_valid():
    b = load("gray-harbor")
    assert validate(b, validate_exchange) == []
    assert validate_exchange(b.exchange) == []


def test_structural_checks_detect_breakage():
    b = load("gray-harbor")
    ex = copy.deepcopy(b.exchange)
    for f in ex["facts"]:
        if f["knowledge"]["scope"] == "secret":
            f["knowledge"] = {"scope": "common", "known_by": []}
            f["presentation"] = "boxed"
    fa = copy.deepcopy(b.first_act)
    fa["act"]["direction"]["text"] += "张三摸了摸黄铜钥匙。"
    fa["act"]["scene"]["place"] = "月球"
    probs = structural_problems(replace(b, exchange=ex, first_act=fa))
    assert any("秘密" in p for p in probs)
    assert any("物件" in p for p in probs)
    assert any("地点" in p for p in probs)
    bad = replace(b, first_act={**fa, "act": {**fa["act"], "present": ["ent_ghost"]}})
    assert any("ent_ghost" in p for p in validate(bad))


def test_prerecorded_turn_outputs_shape():
    pr = load("gray-harbor").prerecorded_run
    for t in pr["turns"]:
        out = t["output"]
        assert out.get("speech") or out.get("action")
        assert set(out) <= {"speech", "action", "structured", "request_sub_channel", "check_request"}
    s = pr["summary"]
    assert {"achievement", "deviations", "candidates", "facts_invoked"} <= set(s)


def test_corrupt_sample_reports_import_invalid(monkeypatch, tmp_path):
    import fireside_samples as fs

    d = tmp_path / "data" / "broken"
    d.mkdir(parents=True)
    (d / "manifest.json").write_text('{"name": "broken", "title": "坏的"}', encoding="utf-8")
    (d / "world.exchange.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(fs, "_builtin_root", lambda: tmp_path / "data")
    with pytest.raises(DomainError) as ei:
        fs.load("broken")
    assert ei.value.code.value == "E_IMPORT_INVALID"
