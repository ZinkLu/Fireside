"""后端用户可见文案的禁用词扫描（06-glossary.md §7；30-contracts/04-errors.md「面向用户的文案不得包含技术词」）。

用 AST 提取会进用户文案的中文字符串：错误构造器的消息参数（ValidationError / PreconditionFailed /
ProviderError / NotFound / ExportFailed / DomainError）、typer.echo 输出、``help=`` / ``description=``
元数据（OpenAPI / CLI --help），以及 fireside-cli 的命令 docstring（typer 会作为帮助文本展示）。
交给 ``fireside_kernel.glossary`` 扫描（与 §7 单一来源同步）。

登记例外（§7 例外 1：设置与 Agent 配置语境允许「模型」）：
- ``fireside-llm/settings.py`` 的「测试连接」错误文案
- ``fireside-server/routers/settings.py`` 的模型槽位 / 用途描述
- ``fireside-server/routers/agents.py`` 的 Agent 档案字段描述
- ``fireside-agents/model.py`` 的角色模板校验文案
- ``fireside-server/doctor.py`` 引用的「设置·花费与模型」分区名
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from fireside_kernel.glossary import find_forbidden_text

CJK = re.compile(r"[\u3400-\u9fff]")

BACKEND = Path(__file__).resolve().parents[1]
LIBS = BACKEND / "libs"
CLI = LIBS / "fireside-cli" / "src"

ERROR_CTORS = {
    "ValidationError",
    "PreconditionFailed",
    "ProviderError",
    "NotFound",
    "ExportFailed",
    "DomainError",
    "VisibilityDenied",
    "Conflict",
}

# §7 例外 (1)：这些文件里的「模型」是设置 / Agent 配置语境，登记放行。
# （config.py 的字段描述是运维文档、不进界面，扫描时整体跳过，见 user_visible_strings。）
MODEL_ALLOWED_FILES = {
    "fireside-llm/src/fireside_llm/settings.py",
    "fireside-server/src/fireside_server/routers/settings.py",
    "fireside-server/src/fireside_server/routers/agents.py",
    "fireside-agents/src/fireside_agents/model.py",
    "fireside-server/src/fireside_server/doctor.py",
}

# 地基验证台是开发工具，docstring 面向开发者（错误消息文案仍扫描）。
DEV_DOC_FILES = {
    "fireside-cli/src/fireside_cli/bench.py",
    "fireside-cli/src/fireside_cli/bench_continuity.py",
    "fireside-cli/src/fireside_cli/bench_observations.py",
}


def _callee_name(node: ast.Call) -> str:
    f = node.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return ""


def _const_texts(node: ast.expr) -> list[str]:
    """常量字符串 / f 字符串的静态段。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        return [v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)]
    return []


def _is_cli_command(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """@xxx_app.command(...) 装饰的函数：docstring 会成为 CLI 帮助文案。"""
    for dec in node.decorator_list:
        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr == "command":
            return True
        if isinstance(dec, ast.Attribute) and dec.attr == "command":
            return True
    return False


def user_visible_strings(
    tree: ast.Module, is_cli: bool, *, docstrings: bool = True, metadata: bool = True
) -> list[str]:
    """只收含中文的字符串：用户文案约定全中文，纯英文片段（标识符 / 环境变量名 / 配置键）不是文案。

    ``metadata=False`` 用于 config.py（Dynaconf / Pydantic 配置描述是运维文档，不进界面）。
    """
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _callee_name(node)
            if name in ERROR_CTORS or name in {"echo", "echo_error"}:
                for arg in node.args:
                    out.extend(_const_texts(arg))
                for kw in node.keywords:
                    if kw.arg in {"message", "msg", "note", "detail", "reason"} or kw.arg is None:
                        out.extend(_const_texts(kw.value))
            if metadata:
                for kw in node.keywords:
                    if kw.arg in {"help", "description", "label", "title", "summary"}:
                        out.extend(_const_texts(kw.value))
        elif is_cli and docstrings and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _is_cli_command(node):
                doc = ast.get_docstring(node)
                if doc:
                    out.append(doc)
    return [s for s in out if CJK.search(s)]


def test_backend_user_copy_has_no_forbidden_words():
    violations: list[str] = []
    for path in sorted(LIBS.glob("*/src/**/*.py")):
        rel = str(path.relative_to(LIBS))
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        allow_model = rel in MODEL_ALLOWED_FILES
        for text in user_visible_strings(
            tree,
            is_cli=str(CLI) in str(path),
            docstrings=rel not in DEV_DOC_FILES,
            metadata=not path.name == "config.py",
        ):
            hits = find_forbidden_text(text, extra_allowed=("模型",) if allow_model else ())
            if hits:
                violations.append(f"{rel} [{','.join(hits)}] {text.strip()[:60]}")
    assert not violations, "后端用户可见文案命中 §7 禁用词：\n" + "\n".join(violations)
