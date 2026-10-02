"""``await f(...).attr`` → ``(await f(...)).attr``（codemod 的优先级修正；只处理单行、括号平衡的调用）。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

PAT = re.compile(r"await ((?:[\w.]+)\((?:[^()]|\([^()]*\))*\))(\.\w+|\[)")


def fix(src: str) -> str:
    return PAT.sub(lambda m: f"(await {m.group(1)}){m.group(2)}", src)


for a in sys.argv[1:]:
    p = Path(a)
    for f in sorted(p.rglob("*.py")) if p.is_dir() else [p]:
        s = f.read_text(encoding="utf-8")
        n = fix(s)
        if n != s:
            f.write_text(n, encoding="utf-8")
            print(f)
