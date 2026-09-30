"""诊断的查询实现。只有对照里的"是不是同一件事"调用模型，其余都是结构查询。"""

import hashlib
import json

from fireside_channel import MessageKind
from fireside_channel.stored import StoredChannelRepository, StoredEventLog, StoredPublicScreen
from fireside_rehearsal import ActUsage
from fireside_rehearsal.settings import resolve_model
from fireside_rehearsal.stored import StoredActRepository
from fireside_store import Store
from fireside_timeline import Branch
from fireside_timeline.stored import StoredTimeline
from fireside_world import Layer
from fireside_world.stored import StoredWikipedia, StoredWorldRepository
from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.usage import RunUsage

from fireside_diagnosis.models import (
    Comparison,
    DepthDiff,
    DiagnosisReport,
    FateDiff,
    IdleFact,
    OocNote,
    Reminder,
)


class MatchPair(BaseModel):
    a: int = Field(description="A 列表里的编号")
    b: int = Field(description="B 列表里的编号")


class MatchOutput(BaseModel):
    pairs: list[MatchPair]


class MatchRecord(BaseModel):
    """缓存：key = 两个列表内容的哈希。幕不可变，同样的输入永远得到同样的配对。"""

    id: str
    pairs: list[tuple[int, int]]


_MATCHER_INSTRUCTIONS = (
    "给你两条平行故事线各自的一组条目（发生的事、成立的设定）。找出 A 与 B 之间说的是同一件事的配对——"
    "同一个状态、或同一类事件，措辞可以完全不同。\n"
    "- 只配真正等价的：『张三杀了李四』与『李四死在张三手里』等价；『张三打了李四』与『张三杀了李四』不等价。\n"
    "- 每个条目最多配一次。没有等价的就不配。编号从 1 开始。"
)


class Diagnostician:
    def __init__(
        self,
        *,
        store: Store,
        worlds: StoredWorldRepository,
        wikipedia: StoredWikipedia,
        channels: StoredChannelRepository,
        screen: StoredPublicScreen,
        events: StoredEventLog,
        acts: StoredActRepository,
        timeline: StoredTimeline,
    ) -> None:
        self._matches = store.collection("diagnosis_matches", MatchRecord)
        self._worlds = worlds
        self._wikipedia = wikipedia
        self._channels = channels
        self._screen = screen
        self._events = events
        self._acts = acts
        self._timeline = timeline

    # ---- 诊断报告（零 LLM）----

    def report(self, branch_id: str) -> DiagnosisReport:  # noqa: C901
        branch = self._require_branch(branch_id)
        channel = self._channels.get_channel(branch.channel_id)
        if channel is None:
            raise KeyError(branch.channel_id)
        chain = self._timeline.lineage(branch.tip_act_id) if branch.tip_act_id else []
        depth = {act_id: i + 1 for i, act_id in enumerate(chain)}
        tip_no = len(chain)

        last_ref: dict[str, int] = {}
        for act_id in chain:
            act = self._acts.get_act(act_id)
            if act and act.summary:
                for fid in act.summary.referenced_fact_ids:
                    last_ref[fid] = depth[act_id]

        dead: list[IdleFact] = []
        dangling: list[IdleFact] = []
        for fact in self._wikipedia.effective_facts(channel.world_id, branch.tip_act_id):
            born = depth.get(fact.born_act_id or "", 0)
            ref = last_ref.get(fact.id)
            idle = tip_no - max(born, ref or 0)
            if idle < 1:
                continue
            item = IdleFact(fact=fact, born_act_no=born, last_referenced_act_no=ref, idle_acts=idle)
            if fact.layer is Layer.WORLD and ref is None:
                dead.append(item)
            else:
                dangling.append(item)

        names = self._names(channel.world_id)
        ooc: list[OocNote] = []
        draft = self._draft(branch_id)
        for act_id in [*chain, *([draft] if draft else [])]:
            act = self._acts.get_act(act_id)
            for m in self._screen.list_by_act(act_id):
                if m.kind is MessageKind.OOC and act:
                    ooc.append(
                        OocNote(act_no=act.no, speaker=names.get(m.speaker_character_id or "", "？"), content=m.content)
                    )

        key = lambda x: -x.idle_acts  # noqa: E731
        return DiagnosisReport(
            tip_act_no=tip_no,
            dead_settings=sorted(dead, key=key),
            dangling=sorted(dangling, key=key),
            ooc_notes=ooc,
        )

    def reminders(self, branch_id: str, member_ids: list[str] | None = None) -> list[Reminder]:
        """事前关联提醒（§9.3）：本幕 / 本段同场的角色之间已有哪些设定。成员资格已定、内容尚未生成时就能查。"""
        branch = self._require_branch(branch_id)
        channel = self._channels.get_channel(branch.channel_id)
        if channel is None:
            raise KeyError(branch.channel_id)
        seats = [s.character_id for s in self._channels.list_seats(channel.id) if not s.is_driver]
        present = [m for m in (member_ids or seats) if m in seats]
        names = self._names(channel.world_id)
        present_names = [names[c] for c in present if c in names]
        chain = self._timeline.lineage(branch.tip_act_id) if branch.tip_act_id else []
        depth = {act_id: i + 1 for i, act_id in enumerate(chain)}
        draft = self._draft(branch_id)
        result: list[Reminder] = []
        for fact in self._wikipedia.effective_facts(channel.world_id, branch.tip_act_id, draft_act_id=draft):
            mentioned = [n for n in present_names if n in fact.statement]
            if len(mentioned) >= 2:
                born = depth.get(fact.born_act_id or "", 0)
                if draft and fact.born_act_id == draft:
                    born = len(chain) + 1
                result.append(Reminder(fact=fact, characters=mentioned, born_act_no=born))
        return result

    # ---- 对照（§8.5 / §9.1）----

    async def compare(self, branch_a: str, branch_b: str, model: str | None = None) -> Comparison:
        a = self._require_branch(branch_a)
        b = self._require_branch(branch_b)
        if a.channel_id != b.channel_id:
            raise ValueError("只能对照同一部剧本里的两条平行线")
        channel = self._channels.get_channel(a.channel_id)
        if channel is None:
            raise KeyError(a.channel_id)
        fork = self._timeline.fork_point(a.tip_act_id, b.tip_act_id)
        chain_a = self._timeline.lineage(a.tip_act_id) if a.tip_act_id else []
        chain_b = self._timeline.lineage(b.tip_act_id) if b.tip_act_id else []
        fork_no = chain_a.index(fork) + 1 if fork else 0
        rest_a, rest_b = chain_a[fork_no:], chain_b[fork_no:]
        usage = RunUsage()

        depths: list[DepthDiff] = []
        for k in range(max(len(rest_a), len(rest_b))):
            act_a = rest_a[k] if k < len(rest_a) else None
            act_b = rest_b[k] if k < len(rest_b) else None
            units_a = self._units(act_a) if act_a else []
            units_b = self._units(act_b) if act_b else []
            pairs = await self._match(units_a, units_b, model, usage) if act_a and act_b else []
            diff = self._diff(units_a, units_b, pairs)
            depths.append(
                DepthDiff(
                    depth=k + 1,
                    act_no_a=fork_no + k + 1 if act_a else None,
                    act_no_b=fork_no + k + 1 if act_b else None,
                    only_a=diff[0],
                    only_b=diff[1],
                    shared=diff[2],
                    difference=len(diff[0]) + len(diff[1]),
                    pending=act_a is None or act_b is None,
                )
            )

        facts_a = self._wikipedia.effective_facts(channel.world_id, a.tip_act_id)
        facts_b = self._wikipedia.effective_facts(channel.world_id, b.tip_act_id)
        ids_a, ids_b = {f.id for f in facts_a}, {f.id for f in facts_b}
        final_a = [f.statement for f in facts_a if f.id not in ids_b]
        final_b = [f.statement for f in facts_b if f.id not in ids_a]
        pairs = await self._match(final_a, final_b, model, usage)
        only_a, only_b, _ = self._diff(final_a, final_b, pairs)

        fates = []
        for name in self._names(channel.world_id).values():
            fa = [s for s in only_a if name in s]
            fb = [s for s in only_b if name in s]
            if fa or fb:
                fates.append(FateDiff(character=name, only_a=fa, only_b=fb))

        return Comparison(
            branch_a=branch_a,
            branch_b=branch_b,
            fork_act_no=fork_no,
            depths=depths,
            final_only_a=only_a,
            final_only_b=only_b,
            fates=fates,
            usage=ActUsage(requests=usage.requests, input_tokens=usage.input_tokens, output_tokens=usage.output_tokens),
        )

    def _units(self, act_id: str) -> list[str]:
        """一幕里可比的结构化条目：发生的事（event）+ 出生在这一幕的设定。"""
        units = [e.description for e in self._events.list_by_act(act_id)]
        act = self._acts.get_act(act_id)
        channel = self._channels.get_channel(act.channel_id) if act else None
        if channel:
            units += [
                f.statement
                for f in self._wikipedia.list_facts(channel.world_id, channel_id=channel.id)
                if f.born_act_id == act_id
            ]
        return units

    async def _match(self, a: list[str], b: list[str], model: str | None, usage: RunUsage) -> list[tuple[int, int]]:
        """返回 (i, j) 配对（0 起）。先按原文精确配，剩下的交给模型；结果缓存。"""
        pairs: list[tuple[int, int]] = []
        used_b: set[int] = set()
        for i, text in enumerate(a):
            j = next((j for j, other in enumerate(b) if j not in used_b and other == text), None)
            if j is not None:
                pairs.append((i, j))
                used_b.add(j)
        rest_a = [i for i in range(len(a)) if i not in {p[0] for p in pairs}]
        rest_b = [j for j in range(len(b)) if j not in used_b]
        if not rest_a or not rest_b:
            return pairs

        key = hashlib.sha256(
            json.dumps([[a[i] for i in rest_a], [b[j] for j in rest_b]], ensure_ascii=False).encode()
        ).hexdigest()
        cached = self._matches.get(key)
        if cached is None:
            agent = Agent(resolve_model(model), output_type=MatchOutput, instructions=_MATCHER_INSTRUCTIONS)
            listing_a = "\n".join(f"[{n}] {a[i]}" for n, i in enumerate(rest_a, 1))
            listing_b = "\n".join(f"[{n}] {b[j]}" for n, j in enumerate(rest_b, 1))
            result = await agent.run(f"【A】\n{listing_a}\n\n【B】\n{listing_b}")
            usage.incr(result.usage)
            found: list[tuple[int, int]] = []
            seen_a: set[int] = set()
            seen_b: set[int] = set()
            for p in result.output.pairs:
                if 1 <= p.a <= len(rest_a) and 1 <= p.b <= len(rest_b) and p.a not in seen_a and p.b not in seen_b:
                    found.append((p.a - 1, p.b - 1))
                    seen_a.add(p.a)
                    seen_b.add(p.b)
            cached = MatchRecord(id=key, pairs=found)
            self._matches.put(cached)
        pairs += [(rest_a[x], rest_b[y]) for x, y in cached.pairs]
        return pairs

    @staticmethod
    def _diff(a: list[str], b: list[str], pairs: list[tuple[int, int]]) -> tuple[list[str], list[str], list[str]]:
        matched_a = {i for i, _ in pairs}
        matched_b = {j for _, j in pairs}
        return (
            [x for i, x in enumerate(a) if i not in matched_a],
            [x for j, x in enumerate(b) if j not in matched_b],
            [a[i] for i, _ in sorted(pairs)],
        )

    # ---- 内部 ----

    def _require_branch(self, branch_id: str) -> Branch:
        branch = self._timeline.get_branch(branch_id)
        if branch is None:
            raise KeyError(branch_id)
        return branch

    def _draft(self, branch_id: str) -> str | None:
        drafts = self._acts.list_drafts(branch_id)
        return drafts[-1].id if drafts else None

    def _names(self, world_id: str) -> dict[str, str]:
        return {c.id: c.name for c in self._worlds.list_characters(world_id)}
