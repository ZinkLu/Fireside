"""一次性迁移脚本：把"同步 UoW"风格的应用层改写成"异步 repos"风格（CONVENTIONS v2 §3）。

做的事（纯文本 / 正则，跑完必须人工复核与跑测试）：
1. ``def f(uow`` / ``def f(self, uow``（含跨行参数）→ ``async def f(repos`` …；
2. 标识符 ``uow`` → ``repos``；类型名 ``XxxUow`` → ``XxxRepos``；
3. ``repos.<repo>.<method>(`` 前补 ``await``（``repos.clock`` / ``repos.collect`` 除外）；
4. 对"第一个参数是 repos 的函数"的调用补 ``await``（``f(repos`` / ``mod.f(repos``），函数名从所有目标文件里收集。

用法：``uv run python scripts/async_codemod.py <file-or-dir> [...]``（就地改写，打印改动的文件）。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

DEF_RE = re.compile(r"^(\s*)def (\w+)\((\s*)(self,\s*|cls,\s*)?(uow|u)\b", re.M)
ASYNC_DEF_RE = re.compile(r"^\s*async def (\w+)\(\s*(?:self,\s*|cls,\s*)?repos\b", re.M)
REPO_CALL_RE = re.compile(r"(?<!await )(?<![\w.])repos\.(?!clock\b|collect\b)(\w+)\.(\w+)\(")
UOW_TYPE_RE = re.compile(r"\b(\w+)Uow\b")


def files(args: list[str]) -> list[Path]:
    out: list[Path] = []
    for a in args:
        p = Path(a)
        out.extend(sorted(p.rglob("*.py")) if p.is_dir() else [p])
    return [p for p in out if "__pycache__" not in p.parts]


def step1(src: str) -> str:
    src = DEF_RE.sub(lambda m: f"{m.group(1)}async def {m.group(2)}({m.group(3)}{m.group(4) or ''}repos", src)
    src = re.sub(r"\buow\b", "repos", src)
    src = UOW_TYPE_RE.sub(lambda m: m.group(1) + "Repos" if m.group(1) not in ("Unit", "") else m.group(0), src)
    return REPO_CALL_RE.sub(r"await repos.\1.\2(", src)


def step2(src: str, async_names: set[str]) -> str:
    def repl(m: re.Match[str]) -> str:
        prefix, name, ws = m.group(1) or "", m.group(2), m.group(3)
        if name not in async_names:
            return m.group(0)
        return f"await {prefix}{name}({ws}repos"

    return re.sub(r"(?<!await )(?<!def )(?<![\w.])((?:\w+\.)?)(\w+)\((\s*)repos\b", repl, src)


def main(argv: list[str]) -> None:
    targets = files(argv)
    texts = {p: step1(p.read_text(encoding="utf-8")) for p in targets}
    names: set[str] = set()
    for t in texts.values():
        names.update(ASYNC_DEF_RE.findall(t))
    for p, t in texts.items():
        new = step2(t, names)
        if new != p.read_text(encoding="utf-8"):
            p.write_text(new, encoding="utf-8")
            print(p)


if __name__ == "__main__":
    main(sys.argv[1:])
