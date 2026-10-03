"""实例的默认 harness 能力（pydantic-ai-harness；20-agents.md §4.8）。

每回合构建一次，挂到该回合的 ``Agent(capabilities=...)`` 上：

- **技能**（``Skills``）：``<根>/common/`` 与 ``<根>/<角色>/`` 下的 ``SKILL.md``。模型先只看到名字与描述，
  需要时用 ``load_capability`` 加载正文——技能正文不常驻上下文。根目录按顺序：内置 → ``$FIRESIDE_HOME/skills``；
  同名技能后者覆盖前者。模板的 ``skill_names`` 可以只开放其中几个。

开关与阈值来自角色模板（``AgentTemplate.harness``，设置页编辑），缺省全开。
- **工具结果外溢**（``ToolOutputLimits`` + ``Spill``）：超长的工具结果只留预览与句柄，模型用
  ``read_tool_result`` 按需回读。外溢存储**只活在这一回合的内存里**：不落盘，也不跨回合、跨席位
  （角色视图里查到的东西不能被别的席位读回，INV-1）。
- **自动压缩**（``TieredCompaction``）：上下文逼近窗口时先清旧的工具结果（内心独白除外），仍超再摘要。
  窗口取模型目录里的值，不用 genai-prices 的登记（后者对部分模型记录有误）。摘要调用走本回合的计量模型，
  记在同一条账本里。

跨回合的上下文管理仍归 memory 的 hydration（每回合从头组装提示词），这里只兜住一回合之内的工具循环。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import yaml
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.workspaces import LocalWorkspaceBackend
from pydantic_ai_harness.compaction import ClearToolResults, SummarizingCompaction, TieredCompaction
from pydantic_ai_harness.skills import Skills
from pydantic_ai_harness.tool_output_limits import Band, Spill, ToolOutputLimits, Truncate

from fireside_agents.model import HarnessSettings

if TYPE_CHECKING:
    from fireside_agents.tools import TurnDeps

logger = logging.getLogger(__name__)

#: 随包发布的技能库。
BUILTIN_SKILLS = Path(__file__).parent / "skills"
COMMON_LIBRARY = "common"
#: 压缩时不清的工具结果：内心独白是这个角色此刻的念头，清掉等于失忆。
KEEP_TOOL_RESULTS = frozenset({"inner_monologue"})

SUMMARY_PROMPT = """你在为一位正在演戏的角色整理"刚才这一回合里发生了什么"。下面这段对话会被你的摘要替换，
所以摘要必须带上继续演下去所需的一切。只用中文，按下面的小标题写，没有内容的小标题可以省略：

## 场面
此刻在哪、谁在场、局面如何。

## 已知
这一回合里查到、想起、确认过的事（人名、物件、设定 id 原样保留）。

## 念头与打算
角色此刻的想法和接下来想做什么。

只输出摘要本身，不要开场白，不要代码块。

<messages>
{messages}
</messages>"""


class TurnSpillStore:
    """一回合的外溢存储（``OverflowStore`` 协议）：内存字典，回合结束即丢弃。"""

    def __init__(self) -> None:
        self._data: dict[str, bytes] = {}

    async def write(self, key: str, data: bytes) -> str:
        self._data[key] = data
        logger.debug("tool output spilled key=%s bytes=%d", key, len(data))
        return key

    async def read(self, handle: str) -> bytes:
        try:
            return self._data[handle]
        except KeyError:
            raise FileNotFoundError(handle) from None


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


def _skills(lib: SkillLibrary, only: tuple[str, ...] | None) -> Skills | None:
    backend = LocalWorkspaceBackend(lib.root)
    if only is None:
        return Skills(lib.libraries, exclude=sorted(lib.shadowed) or None, workspace=backend)
    picked = sorted(n for n in only if n in lib.names)
    return Skills(lib.libraries, include=picked, workspace=backend) if picked else None


def build_capabilities(
    config: HarnessSettings,
    *,
    role: str,
    skill_roots: Sequence[Path],
    context_window: int,
    supports_tools: bool,
) -> list[AbstractCapability[TurnDeps]]:
    """这一回合的 harness 能力。模型不支持工具调用时只剩压缩（技能与回读都要靠工具）。"""
    caps: list[AbstractCapability[TurnDeps]] = []
    if supports_tools and config.skills:
        for lib in skill_libraries(skill_roots, role):
            skills = _skills(lib, config.skill_names)
            if skills is not None:
                caps.append(skills)
    if supports_tools and config.spill:
        spill = Spill(preview_chars=config.spill_preview_chars, then=Truncate(max_chars=config.spill_over_chars))
        caps.append(ToolOutputLimits(bands=[Band(over=config.spill_over_chars, action=spill)], store=TurnSpillStore()))
    if config.compact:
        caps.append(
            TieredCompaction(
                tiers=[
                    ClearToolResults(
                        max_tokens=1, keep_pairs=config.compact_keep_tool_pairs, exclude_tools=KEEP_TOOL_RESULTS
                    ),
                    SummarizingCompaction(
                        max_messages=1, keep_messages=config.compact_keep_messages, summary_prompt=SUMMARY_PROMPT
                    ),
                ],
                target_fraction=config.compact_target_fraction,
                context_window=context_window,
            )
        )
    return caps


__all__ = [
    "BUILTIN_SKILLS",
    "SkillInfo",
    "SkillLibrary",
    "available_skills",
    "TurnSpillStore",
    "build_capabilities",
    "skill_libraries",
]
