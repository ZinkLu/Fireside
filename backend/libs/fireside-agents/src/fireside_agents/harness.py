"""技能库发现（20-agents.md §4.8）：``<根>/common/`` 与 ``<根>/<角色>/`` 下的 ``SKILL.md`` 目录。

本模块保持 harness 中立（只做文件系统扫描，不 import pydantic-ai）：设置页的技能选择
（``available_skills``）与 pydantic-ai harness 的能力构建（``loops/pydantic_ai.build_capabilities``）
共用这里的发现结果。根目录按顺序：内置 → ``$FIRESIDE_HOME/skills``；同名技能后者覆盖前者。
模板的 ``skill_names`` 可以只开放其中几个。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

import yaml

logger = logging.getLogger(__name__)

#: 随包发布的技能库。
BUILTIN_SKILLS = Path(__file__).parent / "skills"
COMMON_LIBRARY = "common"


class SkillLibrary(NamedTuple):
    """一个根目录里这个角色能用的技能：库（相对根目录）、有效的技能名、被后面的根覆盖的技能名。"""

    root: Path
    libraries: list[str]
    names: frozenset[str]
    shadowed: frozenset[str]


def skill_libraries(roots: Sequence[Path], role: str) -> list[SkillLibrary]:
    """每个根目录里这个角色能用的技能库。同名技能后面的根覆盖前面的根，所以同一个名字一回合里只出现一次。"""
    found: list[tuple[Path, list[str], frozenset[str]]] = []
    for root in roots:
        libs = [lib for lib in (COMMON_LIBRARY, role) if (root / lib).is_dir()]
        names = frozenset(d.name for lib in libs for d in (root / lib).iterdir() if (d / "SKILL.md").is_file())
        if names:
            found.append((root, libs, names))
    out: list[SkillLibrary] = []
    for i, (root, libs, names) in enumerate(found):
        later = frozenset().union(*(n for _, _, n in found[i + 1 :]))
        shadowed = names & later
        if names - shadowed:
            out.append(SkillLibrary(root, libs, names - shadowed, shadowed))
    return out


class SkillInfo(NamedTuple):
    """技能目录里的一项（设置页的技能选择用）。"""

    name: str
    description: str
    source: str  # builtin | home | 其它根目录的路径


def available_skills(roots: Sequence[Path], role: str) -> list[SkillInfo]:
    """这个角色能用的技能（已按"后面的根覆盖前面的根"去重）。只读 SKILL.md 的 frontmatter。"""
    out: list[SkillInfo] = []
    for lib in skill_libraries(roots, role):
        source = "builtin" if lib.root == BUILTIN_SKILLS else str(lib.root)
        for name in sorted(lib.names):
            path = next(
                lib.root / d / name / "SKILL.md" for d in lib.libraries if (lib.root / d / name / "SKILL.md").is_file()
            )
            out.append(SkillInfo(name, _description(path), source))
    return sorted(out, key=lambda s: s.name)


def _description(skill_md: Path) -> str:
    text = skill_md.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return ""
    front, _, _ = text[3:].partition("\n---")
    try:
        meta = yaml.safe_load(front) or {}
    except yaml.YAMLError:
        logger.warning("skill %s has invalid frontmatter", skill_md, exc_info=True)
        return ""
    return str(meta.get("description", "")) if isinstance(meta, dict) else ""


__all__ = [
    "BUILTIN_SKILLS",
    "COMMON_LIBRARY",
    "SkillInfo",
    "SkillLibrary",
    "available_skills",
    "skill_libraries",
]
