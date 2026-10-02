"""T-MEM-10 / V-2c：fireside_memory 无模块级可变对象、类上无缓存字段；事件只经 visible_events（INV-1）。"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import fireside_memory

PKG = Path(fireside_memory.__file__).parent
MUTABLE_CALLS = {"dict", "list", "set", "defaultdict", "OrderedDict", "deque", "Counter", "WeakValueDictionary"}


def _files():
    return sorted(p for p in PKG.rglob("*.py"))


def _is_mutable(node: ast.AST) -> bool:
    if isinstance(node, ast.List | ast.Dict | ast.Set | ast.ListComp | ast.DictComp | ast.SetComp):
        return True
    if isinstance(node, ast.Call):
        f = node.func
        name = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")
        return name in MUTABLE_CALLS or "cache" in name.lower()
    return False


def test_no_module_level_mutable_state():
    offenders = []
    for p in _files():
        tree = ast.parse(p.read_text("utf-8"))
        for node in tree.body:
            targets: list[ast.AST] = []
            value = None
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign):
                targets, value = [node.target], node.value
            if value is None:
                continue
            names = [t.id for t in targets if isinstance(t, ast.Name)]
            if names == ["__all__"]:
                continue
            # 只读常量表（大写名，内容为字符串字面量的 dict）允许
            if all(n.isupper() or n.startswith("_") and n[1:].isupper() for n in names) and isinstance(value, ast.Dict):
                continue
            if _is_mutable(value):
                offenders.append(f"{p.name}:{node.lineno}")
        for cls in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
            for stmt in cls.body:
                if isinstance(stmt, ast.Assign | ast.AnnAssign):
                    v = stmt.value
                    if v is not None and _is_mutable(v):
                        offenders.append(f"{p.name}:{cls.name}:{stmt.lineno}")
                    tgt = stmt.targets[0] if isinstance(stmt, ast.Assign) else stmt.target
                    if isinstance(tgt, ast.Name) and re.search(r"(^|_)(cache|memo)s?$", tgt.id.lower()):
                        offenders.append(f"{p.name}:{cls.name}.{tgt.id}")
    assert offenders == []


def test_events_only_via_visible_events():
    """memory 不直接调用事件仓储（repos.events.*）或作者视图。"""
    for p in _files():
        src = p.read_text("utf-8")
        assert "uow.events" not in src, p
        assert "repos.events" not in src, p
        assert "author_view_events" not in src, p
        assert ".by_acts(" not in src, p
