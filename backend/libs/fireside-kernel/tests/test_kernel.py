import os
import re
from pathlib import Path

import pytest
from fireside_kernel.config import load_config, load_config_dict
from fireside_kernel.errors import HTTP_STATUS_BY_CODE, ErrorCode, ValidationError
from fireside_kernel.events import BufferedCollector, DomainEvent, InProcessEventBus, SeatChanged
from fireside_kernel.ids import new_id, parse_id
from fireside_kernel.money import cost_from_tokens
from fireside_kernel.text import act_no_zh, find_mentions, normalize_statement, statement_hash
from pydantic import BaseModel

DESIGN = Path(__file__).resolve().parents[4] / "design" / "30-contracts" / "04-errors.md"


def test_ids_monotonic_and_parse():
    ids = [new_id("act") for _ in range(20000)]
    assert ids == sorted(ids) and len(set(ids)) == len(ids) and all(len(i) == 30 for i in ids)
    assert parse_id(ids[0], "act") == ids[0]
    with pytest.raises(ValidationError):
        parse_id(ids[0], "seat")


def test_error_codes_match_contract():
    text = DESIGN.read_text(encoding="utf-8")
    documented = set(re.findall(r"^\| `(E_[A-Z_]+)` \|", text, re.M))
    assert documented == {c.value for c in ErrorCode}
    assert set(HTTP_STATUS_BY_CODE) == set(ErrorCode)


def test_bus_isolates_subscriber_errors():
    bus = InProcessEventBus()
    got = []
    bus.subscribe(SeatChanged, lambda e: (_ for _ in ()).throw(RuntimeError("boom")))
    bus.subscribe(DomainEvent, got.append)
    bus.publish([SeatChanged(channel_id="c", seat_id="s")])
    assert len(got) == 1
    col = BufferedCollector()
    col.collect(SeatChanged(channel_id="c", seat_id="s"))
    assert len(col.drain()) == 1 and len(col) == 0


def test_text_tools():
    assert normalize_statement("  Hello，世界。 ") == normalize_statement("hello,世界")
    assert statement_hash("A。") == statement_hash("a")
    m = find_mentions("张三丰与张师傅，Anna 不是 Ann", {"张三": "a", "张三丰": "b", "张师傅": "a", "Ann": "c"})
    assert [x.entity_id for x in m] == ["b", "a", "c"]
    assert [act_no_zh(n) for n in (1, 10, 12, 21)] == ["第一幕", "第十幕", "第十二幕", "第二十一幕"]
    assert cost_from_tokens(1_000_000, 3_000_000) == 3_000_000 and cost_from_tokens(1, 1) == 0


class _Server(BaseModel):
    port: int = 8000
    bind: str = "127.0.0.1"
    debug: bool = False


class _Root(BaseModel):
    server: _Server = _Server()


def test_config_multi_yaml_and_env(tmp_path, monkeypatch):
    (tmp_path / "00-base.yaml").write_text("server:\n  port: 8000\n  bind: 127.0.0.1\n", encoding="utf-8")
    (tmp_path / "10-local.yaml").write_text("server:\n  port: 9001\n", encoding="utf-8")
    monkeypatch.setenv("FIRESIDE_SERVER__DEBUG", "true")
    cfg = load_config(_Root, [tmp_path])
    assert cfg.server.port == 9001 and cfg.server.bind == "127.0.0.1" and cfg.server.debug is True
    monkeypatch.setenv("FIRESIDE_CONFIG", str(tmp_path / "00-base.yaml"))
    assert load_config_dict()["server"]["port"] == 8000


def test_config_invalid_reports_key(tmp_path):
    (tmp_path / "a.yaml").write_text("server:\n  port: notanumber\n", encoding="utf-8")
    with pytest.raises(ValidationError) as ei:
        load_config(_Root, [tmp_path])
    assert ei.value.details["errors"][0]["key"] == "server.port"
