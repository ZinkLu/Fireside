"""一次性迁移脚本：把同步测试改写成 pytest-asyncio 风格（CONVENTIONS v2 §6）。跑完必须人工复核。

- ``def test_x(`` → ``async def test_x(``（用到 ``make_env`` 的测试补 ``tmp_path`` 参数）；
- ``make_env()`` → ``await make_env(tmp_path)``；``seed(env`` → ``await seed(env``；
- ``with env.uow() as u:`` → ``async with env.write() as u:``；``with env.uow(readonly=True) as u:`` → ``async with env.read() as u:``；
- 删除独立成行的 ``u.commit()``；
- ``u.<repo>.<method>(`` 补 ``await``；对异步用例的调用（``mod.f(u`` / ``f(u``）补 ``await``——用例名从 libs 源码收集。

用法：``uv run python scripts/async_test_codemod.py <file-or-dir> [...]``
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

LIBS = Path(__file__).resolve().parents[1] / "libs"
ASYNC_DEF_RE = re.compile(r"^\s*async def (\w+)\(\s*(?:self,\s*|cls,\s*)?repos\b", re.M)
UOW_NAMES = r"(?:u|uow|u2|repos|env\.repos)"


def async_use_cases() -> set[str]:
    names: set[str] = set()
    for p in LIBS.glob("*/src/**/*.py"):
        names.update(ASYNC_DEF_RE.findall(p.read_text(encoding="utf-8")))
    return names


def convert(src: str, names: set[str]) -> str:
    out_lines: list[str] = []
    lines = src.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^def (test_\w+)\((.*)$", line)
        if m:
            # 找到函数体，看是否用了 make_env
            j = i + 1
            body: list[str] = []
            while j < len(lines) and (lines[j].startswith(" ") or lines[j] == ""):
                body.append(lines[j])
                j += 1
            params = m.group(2)
            if "make_env(" in "\n".join(body) and "tmp_path" not in params:
                params = "tmp_path, " + params if not params.startswith(")") else "tmp_path" + params
            line = f"async def {m.group(1)}({params}"
        if re.fullmatch(r"\s*(?:u|uow|u2)\.commit\(\)\s*", line):
            i += 1
            continue
        out_lines.append(line)
        i += 1
    s = "\n".join(out_lines)
    s = re.sub(r"(?<!await )\bmake_env\(\)", "await make_env(tmp_path)", s)
    s = re.sub(r"(?<!await )(?<![\w.])seed\(env", "await seed(env", s)
    s = re.sub(r"\bwith env\.uow\(readonly=True\) as (\w+):", r"async with env.read() as \1:", s)
    s = re.sub(r"\bwith env\.uow\(\) as (\w+):", r"async with env.write() as \1:", s)
    s = re.sub(
        rf"(?<!await )(?<![\w.])({UOW_NAMES})\.(?!clock\b|collect\b|commit\b)(\w+)\.(\w+)\(", r"await \1.\2.\3(", s
    )

    def repl(m: re.Match[str]) -> str:
        prefix, name, ws, arg = m.group(1) or "", m.group(2), m.group(3), m.group(4)
        if name not in names:
            return m.group(0)
        return f"await {prefix}{name}({ws}{arg}"

    return re.sub(rf"(?<!await )(?<!def )(?<![\w.])((?:\w+\.)?)(\w+)\((\s*)({UOW_NAMES})\b", repl, s)


def asyncify_helpers(s: str) -> str:
    """含 ``await`` 的模块级同步函数改成 ``async def``，并给对它们的调用补 ``await``；反复直到不动。"""
    while True:
        changed: set[str] = set()
        blocks = re.split(r"(?m)^(?=(?:async )?def |class |@)", s)
        for b in blocks:
            m = re.match(r"def (\w+)\(", b)
            if m and re.search(r"\bawait\b", b):
                changed.add(m.group(1))
        if not changed:
            return s
        for name in changed:
            s = re.sub(rf"(?m)^def {name}\(", f"async def {name}(", s)
            s = re.sub(rf"(?<!await )(?<!def )(?<![\w.]){name}\(", f"await {name}(", s)


def main(argv: list[str]) -> None:
    names = async_use_cases()
    for a in argv:
        p = Path(a)
        for f in sorted(p.rglob("*.py")) if p.is_dir() else [p]:
            src = f.read_text(encoding="utf-8")
            new = asyncify_helpers(convert(src, names))
            if new != src:
                f.write_text(new, encoding="utf-8")
                print(f)


if __name__ == "__main__":
    main(sys.argv[1:])
