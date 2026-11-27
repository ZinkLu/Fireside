import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import pytest
from fireside_kernel.config import load_config, load_config_dict
from fireside_kernel.errors import HTTP_STATUS_BY_CODE, ErrorCode, ValidationError
from fireside_kernel.events import BufferedCollector, DomainEvent, InProcessEventBus
from fireside_kernel.front_matter import normalize_newlines, split_front_matter
from fireside_kernel.ids import new_id, parse_id, register_prefixes
from fireside_kernel.money import cost_from_tokens
from fireside_kernel.text import normalize_name
from pydantic import BaseModel

FRONTEND_ERRORS = Path(__file__).resolve().parents[4] / "frontend/packages/web/src/shared/i18n/errors.ts"


@dataclass(frozen=True, kw_only=True)
class _Changed(DomainEvent):
    name: ClassVar[str] = "test.changed"
    key: str


def test_ids_monotonic_and_parse():
    register_prefixes({"gam": "Game"})
    ids = [new_id("gam") for _ in range(20000)]
    assert ids == sorted(ids) and len(set(ids)) == len(ids) and all(len(i) == 30 for i in ids)
    assert parse_id(ids[0], "gam") == ids[0]
    with pytest.raises(ValidationError):
        parse_id(ids[0], "seat")


def test_id_prefixes_must_be_registered_once_per_kind():
    with pytest.raises(ValueError, match="unknown id prefix"):
        new_id("unregistered")
    register_prefixes({"tst": "Test"})
    register_prefixes({"tst": "Test"})
    assert new_id("tst").startswith("tst_")
    with pytest.raises(ValueError, match="already registered"):
        register_prefixes({"tst": "Other"})
    with pytest.raises(ValueError, match="invalid id prefix"):
        register_prefixes({"Bad_Prefix": "Bad"})


def test_error_codes_have_http_status_and_frontend_copy():
    text = FRONTEND_ERRORS.read_text(encoding="utf-8")
    translated = set(re.findall(r"^\s+(E_[A-Z_]+):", text, re.M))
    assert translated == {c.value for c in ErrorCode}
    assert set(HTTP_STATUS_BY_CODE) == set(ErrorCode)


def test_bus_isolates_subscriber_errors():
    bus = InProcessEventBus()
    got = []
    bus.subscribe(_Changed, lambda e: (_ for _ in ()).throw(RuntimeError("boom")))
    bus.subscribe(DomainEvent, got.append)
    bus.publish([_Changed(key="s")])
    assert len(got) == 1
    col = BufferedCollector()
    col.collect(_Changed(key="s"))
    assert len(col.drain()) == 1 and len(col) == 0


def test_text_tools():
    assert normalize_name(" M a r a ") == normalize_name("Mara") and normalize_name("ＡＢ") == normalize_name("ab")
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


def test_config_yaml_error_does_not_leak_secret_line(tmp_path, caplog):
    secret = "sk-LEAK-SECRET-999"
    (tmp_path / "a.yaml").write_text(f"api_key: [{secret}\n", encoding="utf-8")
    with caplog.at_level(logging.ERROR), pytest.raises(ValidationError) as ei:
        load_config_dict([tmp_path])
    assert secret not in str(ei.value)
    assert secret not in repr(ei.value.details)
    assert secret not in caplog.text
    assert ei.value.details["files"]


def test_front_matter_split():
    assert split_front_matter("a.md", "Body") == ({}, "Body")
    text = normalize_newlines("\ufeff---\r\nname: A\r\n---\r\n\r\nBody")
    assert split_front_matter("a.md", text) == ({"name": "A"}, "Body")
    assert split_front_matter("a.md", "---\n---\n\n---\nBody") == ({}, "---\nBody")
    with pytest.raises(ValidationError, match="a.md"):
        split_front_matter("a.md", "---\nname: A\n")
    with pytest.raises(ValidationError, match="key-value mapping"):
        split_front_matter("a.md", "---\n- A\n---\n")
