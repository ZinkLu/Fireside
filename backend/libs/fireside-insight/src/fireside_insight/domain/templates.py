"""模板句（resources/templates.zh-CN.toml）。只陈述事实，受禁用词表约束（T-INS-18）。"""

from __future__ import annotations

import functools
import logging
import tomllib
from importlib import resources
from typing import Any

from fireside_kernel.text import act_no_zh

logger = logging.getLogger(__name__)

RESOURCE = "templates.zh-CN.toml"


@functools.cache
def load_templates() -> dict[str, Any]:  # TOML 文档：开放的键值树
    raw = (resources.files("fireside_insight") / "resources" / RESOURCE).read_text("utf-8")
    data = tomllib.loads(raw)
    logger.debug("insight templates loaded: %s", sorted(data))
    return data


def all_sentences() -> list[str]:
    out: list[str] = []
    for section in load_templates().values():
        out.extend(v for v in section.values() if isinstance(v, str))
    return out


def render(section: str, key: str, **values: object) -> str:
    t = load_templates()[section][key]
    return t.format(**values)


def co_presence_text(predicate: str, a: str, b: str, qualifier: str | None, where: str) -> str:
    sec = load_templates()["co_presence"]
    if predicate in ("related_to", "owes") and not qualifier:
        key = f"{predicate}_plain"
    else:
        key = predicate if predicate in sec else "default"
    if where == render("where", "world"):
        where = render("where", "world_settled")
    return sec[key].format(a=a, b=b, qualifier=qualifier or "", where=where)


def where_text(depth: int | None, *, line_name: str | None = None) -> str:
    """出生处："第七幕" / "第七幕（另一条线名）" / "世界设定"。"""
    if depth is None:
        return render("where", "world")
    act = act_no_zh(depth)
    if line_name:
        return render("where", "other_line", act=act, line=line_name)
    return act
