"""推演循环的实现（ActRunner）。

一幕 = 驱动席串行追加的若干段（ADR-0002）。每段展开成步骤排进 act.queue，逐个执行：

    开场段   导演提示（编剧模式）→ 旁白 → rounds × 各角色一轮（主公屏）→ 总结
    公屏段   [旁白] → rounds × 各角色一轮 → 总结
    私聊段   [驱动席写的场景说明] → rounds × 各成员一轮（私聊子 channel）→ 关闭 + 降级摘要 → 总结

可见性由构造保证（P2）：每一轮的 prompt 都从 hydration 投影现拼——导演提示在各自的
导演指令子 channel、私聊只有成员看得见、裁定过程谁都看不见、桌外不进角色层。
世界设定只给"众所周知"的那部分；channel 层设定是作者的记录，角色知道的经过来自投影本身。

轮到人占的席位时停下（act.awaiting），等 submit_turn 接着跑（P3）。
一段中途失败（缺 key、网络、模型输出不合法）时回滚这一段；开场段失败则整幕弃掉。
"""

import random
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from fireside_channel import Channel, Event, Message, MessageKind, Mode, Occupant, Seat, SubChannelKind
from fireside_channel.stored import MembershipHydrator, StoredChannelRepository, StoredEventLog, StoredPublicScreen
from fireside_timeline.stored import StoredTimeline
from fireside_world import CharacterProfile, Fact, FactTermination, Layer, Origin
from fireside_world.stored import StoredWikipedia, StoredWorldRepository
from pydantic_ai.usage import RunUsage

from fireside_rehearsal.act import Act, ActSummary, ActUsage, Step, StepKind, TerminationCandidate
from fireside_rehearsal.actor import ActorTurn, PlayerTurn
from fireside_rehearsal.agents import (
    build_actor_agent,
    build_adjudicator_agent,
    build_director_agent,
    build_narrator_agent,
    build_summarizer_agent,
)
from fireside_rehearsal.stored import StoredActRepository

_HISTORY_LINES = 60  # 喂给角色的经过最多多少行（压缩 / 蒸馏是后续的正交问题，PRD §7.3）


@dataclass
class _Ctx:
    """一次推进所需的只读上下文 + 本次的用量累计。"""

    channel: Channel
    act: Act
    characters: dict[str, CharacterProfile]
    seats: dict[str, Seat]  # character_id → 席位
    trpg: bool
    usage: RunUsage = field(default_factory=RunUsage)

    @property
    def model(self) -> str | None:
        return self.act.model

    def name(self, character_id: str | None) -> str:
        profile = self.characters.get(character_id or "")
        return profile.name if profile else "旁白"


def _actor_of(step: Step) -> str:
    if step.character_id is None:
        raise ValueError(f"步骤 {step.kind} 缺少角色")
    return step.character_id


class RehearsalService:
    def __init__(
        self,
        *,
        worlds: StoredWorldRepository,
        channels: StoredChannelRepository,
        screen: StoredPublicScreen,
        events: StoredEventLog,
        wikipedia: StoredWikipedia,
        acts: StoredActRepository,
        timeline: StoredTimeline,
        hydrator: MembershipHydrator,
    ) -> None:
        self._worlds = worlds
        self._channels = channels
        self._screen = screen
        self._events = events
        self._wikipedia = wikipedia
        self._acts = acts
        self._timeline = timeline
        self._hydrator = hydrator
        self._busy: set[str] = set()

    # ---- 查询 ----

    def draft_for(self, branch_id: str) -> Act | None:
        """当前线上尚未定稿的草稿幕（挂在 tip 之下）。"""
        drafts = self._acts.list_drafts(branch_id)
        return drafts[-1] if drafts else None

    def is_busy(self, act_id: str) -> bool:
        return act_id in self._busy

    def recover_interrupted(self) -> None:
        """启动时调用：进程在推演中途退出留下的半截段一律回滚（等人的那种不算半截）。"""
        for channel in self._channels.list_channels():
            for act in self._acts.list_acts(channel.id):
                if not act.committed and act.queue and act.awaiting is None:
                    self._rollback_segment(act)

    # ---- 推演：开幕与追加段 ----

    async def run_act(
        self,
        branch_id: str,
        direction: str,
        *,
        model: str | None = None,
        rounds: int = 2,
        narrate: bool = True,
        director_notes: dict[str, str] | None = None,
        auto_direct: bool = True,
    ) -> Act:
        branch = self._timeline.get_branch(branch_id)
        if branch is None:
            raise KeyError(branch_id)
        channel = self._require_channel(branch.channel_id)
        if self.draft_for(branch_id) is not None:
            raise ValueError("这条线上有未定稿的一幕，请先定稿或弃掉")

        tip = branch.tip_act_id
        no = len(self._timeline.lineage(tip)) + 1 if tip else 1
        actors = self._actor_seats(channel)
        notes = {k: v.strip() for k, v in (director_notes or {}).items() if v.strip()}
        act = Act(
            channel_id=channel.id,
            branch_id=branch.id,
            parent_act_id=tip,
            no=no,
            direction=direction,
            director_notes={k: v for k, v in notes.items() if k in {s.character_id for s in actors}},
            model=model,
        )
        self._acts.save_act(act)

        perms = channel.effective_permissions()
        trpg = channel.mode is Mode.TRPG
        steps: list[Step] = []
        if perms.director_channel and (act.director_notes or auto_direct):
            steps.append(Step(kind=StepKind.DIRECT, channel_id=channel.id, text="auto" if auto_direct else ""))
        if perms.narrator and (narrate or trpg):  # TRPG 下障碍只能经旁白抵达玩家
            steps.append(Step(kind=StepKind.NARRATE, channel_id=channel.id))
        steps += self._rounds(channel.id, [s.character_id for s in actors], rounds)
        steps.append(Step(kind=StepKind.SUMMARIZE, channel_id=channel.id))
        return await self._run_segment(act, steps)

    async def add_public_segment(
        self,
        act_id: str,
        *,
        rounds: int = 1,
        narration: str = "",
        narrate: bool = False,
        model: str | None = None,
    ) -> Act:
        act = self._require_draft(act_id)
        channel = self._require_channel(act.channel_id)
        if model:
            act.model = model
        steps: list[Step] = []
        if narration.strip():
            steps.append(Step(kind=StepKind.NARRATE, channel_id=channel.id, text=narration.strip()))
        elif narrate and channel.effective_permissions().narrator:
            steps.append(Step(kind=StepKind.NARRATE, channel_id=channel.id))
        steps += self._rounds(channel.id, [s.character_id for s in self._actor_seats(channel)], rounds)
        steps.append(Step(kind=StepKind.SUMMARIZE, channel_id=channel.id))
        return await self._run_segment(act, steps)

    async def add_private_segment(
        self,
        act_id: str,
        member_ids: list[str],
        *,
        rounds: int = 2,
        location: str = "",
        setup: str = "",
        model: str | None = None,
    ) -> Act:
        """私聊（§6.4）：由驱动席开辟，Agent 只能申请。只有成员能看见内容，关闭时投递降级摘要。"""
        act = self._require_draft(act_id)
        channel = self._require_channel(act.channel_id)
        if not channel.effective_permissions().private:
            raise ValueError("这种模式不开私下场景")
        actor_ids = [s.character_id for s in self._actor_seats(channel)]
        members = [m for m in dict.fromkeys(member_ids) if m in actor_ids]
        if len(members) < 2:
            raise ValueError("私下场景至少要两个在席的角色")
        if model:
            act.model = model
        sub = Channel(
            world_id=channel.world_id,
            name="私下",
            mode=channel.mode,
            parent_id=channel.id,
            kind=SubChannelKind.PRIVATE,
            attached_act_id=act.id,
            member_character_ids=members,
            location=location.strip(),
        )
        self._channels.save_channel(sub)
        steps: list[Step] = []
        if setup.strip():
            steps.append(Step(kind=StepKind.NARRATE, channel_id=sub.id, text=setup.strip()))
        steps += self._rounds(sub.id, members, rounds)
        steps.append(Step(kind=StepKind.CLOSE, channel_id=sub.id))
        steps.append(Step(kind=StepKind.SUMMARIZE, channel_id=channel.id))
        return await self._run_segment(act, steps, new_channel_ids=[sub.id])

    def add_narration(self, act_id: str, content: str) -> Act:
        """驱动席亲笔的一句旁白，直接落在主公屏（旁白职能）。不调模型，不重做总结。"""
        act = self._require_draft(act_id)
        channel = self._require_channel(act.channel_id)
        if not channel.effective_permissions().narrator:
            raise ValueError("这种模式不开旁白")
        with self._guard(act.id):
            self._post(act, channel.id, MessageKind.NARRATION, None, content.strip())
            self._acts.save_act(act)
        return act

    async def submit_turn(
        self,
        act_id: str,
        character_id: str,
        *,
        action: str = "",
        dialogue: str = "",
        attempt: str = "",
        ooc: str = "",
    ) -> Act:
        """人占的席位写下这一轮（P3），推演循环接着往下跑。"""
        act = self._require_draft(act_id)
        if act.awaiting is None or act.awaiting.character_id != character_id:
            raise ValueError("现在没轮到这个角色")
        ctx = self._context(act)
        turn: ActorTurn = (
            PlayerTurn(action=action, dialogue=dialogue, attempt=attempt, ooc=ooc)
            if ctx.trpg
            else ActorTurn(action=action, dialogue=dialogue)
        )
        with self._guard(act.id):
            step = act.awaiting
            act.awaiting = None
            self._write_turn(ctx, step, turn)
            act.queue.pop(0)
            self._acts.save_act(act)
            await self._advance_or_rollback(ctx)
        return act

    # ---- 定稿 / 弃掉 ----

    def commit_act(self, branch_id: str, act_id: str) -> Act:
        act = self._acts.get_act(act_id)
        if act is None:
            raise KeyError(act_id)
        if act.committed:
            raise ValueError("这一幕已经定稿")
        if act.branch_id != branch_id:
            raise ValueError("这一幕不是这条平行线上的草稿")
        if act.in_progress or act.id in self._busy:
            raise ValueError("这一幕还没推完")
        if act.summary is None:
            raise ValueError("这一幕还没有总结")
        self._timeline.commit(branch_id, act_id)
        act.committed = True
        self._acts.save_act(act)
        for sub in self._channels.list_sub_channels(act.channel_id, act.id):
            if not sub.closed:  # 幕结束时关闭（§6.4）
                self._channels.save_channel(sub.model_copy(update={"closed": True}))
        return act

    def discard_draft(self, act_id: str) -> None:
        act = self._acts.get_act(act_id)
        if act is None:
            return
        if act.committed:
            raise ValueError("已定稿的幕不可弃")
        if act.id in self._busy:
            raise ValueError("这一幕正在推演中")
        self._screen.delete_by_act(act_id)
        self._events.delete_by_act(act_id)
        self._wikipedia.discard_born_in(act_id)
        for sub in self._channels.list_sub_channels(act.channel_id, act.id):
            self._channels.delete_channel(sub.id)
        self._acts.delete_act(act_id)

    # ---- 总结的裁决：抛给人的小决策（§9.3）----

    def accept_candidate(self, act_id: str, candidate_id: str) -> Fact:
        """收进设定。若它与既有设定矛盾，收下即表示"新的作数"：旧的那条在本幕终止。"""
        act, summary = self._require_summary(act_id)
        candidate = next((f for f in summary.fact_candidates if f.id == candidate_id), None)
        if candidate is None:
            raise KeyError(candidate_id)
        duplicates = self._wikipedia.find_conflicts(candidate)
        if duplicates:
            raise ValueError(f"与既有设定重复：{duplicates[0].statement}")
        self._wikipedia.add_fact(candidate)
        superseded = summary.conflicts.get(candidate.id)
        if superseded:
            self._wikipedia.terminate(superseded, act.id)
        if candidate.id in summary.dismissed_ids:
            summary.dismissed_ids.remove(candidate.id)
            self._acts.save_act(act)
        return candidate

    def accept_termination(self, act_id: str, termination_id: str) -> FactTermination:
        act, summary = self._require_summary(act_id)
        candidate = next((t for t in summary.termination_candidates if t.id == termination_id), None)
        if candidate is None:
            raise KeyError(termination_id)
        return self._wikipedia.terminate(candidate.fact_id, act.id)

    def dismiss(self, act_id: str, item_id: str) -> Act:
        """不收这条候选 / 这条终止不作数。只是界面状态，不写设定库。"""
        act, summary = self._require_summary(act_id)
        if item_id not in summary.dismissed_ids:
            summary.dismissed_ids.append(item_id)
            self._acts.save_act(act)
        return act

    # ---- 段的执行与回滚 ----

    async def _run_segment(self, act: Act, steps: list[Step], new_channel_ids: list[str] | None = None) -> Act:
        if act.in_progress:
            for channel_id in new_channel_ids or []:
                self._channels.delete_channel(channel_id)
            raise ValueError("这一幕还有一段没推完（在等人写这一轮）")
        with self._guard(act.id):
            act.queue = steps
            act.awaiting = None
            act.segment_start_seq = act.next_seq
            act.segment_channel_ids = list(new_channel_ids or [])
            self._acts.save_act(act)
            await self._advance_or_rollback(self._context(act))
        return act

    async def _advance_or_rollback(self, ctx: _Ctx) -> None:
        try:
            await self._advance(ctx)
        except BaseException:
            self._rollback_segment(ctx.act)
            raise
        finally:
            self._record_usage(ctx)

    async def _advance(self, ctx: _Ctx) -> None:
        act = ctx.act
        while act.queue:
            step = act.queue[0]
            seat = ctx.seats.get(step.character_id or "")
            if step.kind is StepKind.TURN and seat is not None and seat.occupant is Occupant.HUMAN:
                act.awaiting = step  # 停下等人
                self._acts.save_act(act)
                return
            await self._execute(ctx, step)
            act.queue.pop(0)
            self._acts.save_act(act)
        act.segments += 1
        act.segment_channel_ids = []
        self._acts.save_act(act)

    def _rollback_segment(self, act: Act) -> None:
        if act.segments == 0:
            self._busy.discard(act.id)
            self.discard_draft(act.id)  # 开场段就失败：整幕不存在
            return
        self._screen.delete_by_act(act.id, from_seq=act.segment_start_seq)
        self._events.delete_by_act(act.id, from_seq=act.segment_start_seq)
        for channel_id in act.segment_channel_ids:
            self._channels.delete_channel(channel_id)
        act.queue = []
        act.awaiting = None
        act.next_seq = act.segment_start_seq
        act.segment_channel_ids = []
        self._acts.save_act(act)

    async def _execute(self, ctx: _Ctx, step: Step) -> None:
        match step.kind:
            case StepKind.DIRECT:
                await self._direct(ctx, auto=step.text == "auto")
            case StepKind.NARRATE:
                await self._narrate(ctx, step)
            case StepKind.TURN:
                await self._agent_turn(ctx, step)
            case StepKind.ADJUDICATE:
                await self._adjudicate(ctx, step)
            case StepKind.CLOSE:
                self._close(ctx, step)
            case StepKind.SUMMARIZE:
                await self._summarize(ctx)

    # ---- 各步骤 ----

    async def _direct(self, ctx: _Ctx, *, auto: bool) -> None:
        """导演职能：每个角色一条私下提示，落在各自的导演指令子 channel（彼此不可见）。"""
        act = ctx.act
        cast = [s.character_id for s in self._actor_seats(ctx.channel)]
        notes = dict(act.director_notes)
        missing = [cid for cid in cast if cid not in notes]
        if missing and auto:
            agent = build_director_agent(ctx.model)
            roster = "\n".join(f"- {ctx.name(cid)}：{ctx.characters[cid].persona}" for cid in missing)
            prompt = (
                f"【本幕方向】\n{act.direction}\n\n"
                f"【需要提示的角色】\n{roster}\n\n"
                f"【设定（作者全知）】\n{self._fact_lines(self._author_facts(ctx))}\n\n"
                f"【此前经过（作者视图）】\n{self._author_history(ctx)}"
            )
            result = await agent.run(prompt)
            ctx.usage.incr(result.usage)
            by_name = {ctx.name(cid): cid for cid in missing}
            for note in result.output.notes:
                cid = by_name.get(note.character.strip())
                if cid and note.note.strip():
                    notes.setdefault(cid, note.note.strip())
        for cid in cast:
            if cid not in notes:
                continue
            sub = self._sub_channel(ctx, SubChannelKind.DIRECTOR, members=[cid])
            self._post(act, sub.id, MessageKind.DIRECTION, None, notes[cid])

    async def _narrate(self, ctx: _Ctx, step: Step) -> None:
        text = step.text
        if not text:
            agent = build_narrator_agent(ctx.model, trpg=ctx.trpg)
            present = "、".join(ctx.name(s.character_id) for s in self._actor_seats(ctx.channel))
            prompt = (
                f"【{'GM 设下的障碍' if ctx.trpg else '驱动席的方向（背景，不要宣布）'}】\n{ctx.act.direction}\n\n"
                f"【在场】{present}\n\n"
                f"【众所周知的设定】\n{self._fact_lines(self._public_facts(ctx))}\n\n"
                f"【公屏上此前的经过】\n{self._public_history(ctx)}"
            )
            result = await agent.run(prompt)
            ctx.usage.incr(result.usage)
            text = result.output.text.strip()
        if text:
            self._post(ctx.act, step.channel_id, MessageKind.NARRATION, None, text)

    async def _agent_turn(self, ctx: _Ctx, step: Step) -> None:
        cid = _actor_of(step)
        profile = ctx.characters[cid]
        seat = ctx.seats[cid]
        persona = (seat.player_persona or "talker") if ctx.trpg else None
        agent = build_actor_agent(profile, ctx.model, player_persona=persona)
        result = await agent.run(self.actor_prompt(ctx, step))
        ctx.usage.incr(result.usage)
        self._write_turn(ctx, step, result.output)

    def _write_turn(self, ctx: _Ctx, step: Step, turn: ActorTurn) -> None:
        """一轮的回写：台词进所在 channel，动作记成 event；TRPG 的尝试排进裁定、桌外发言进桌外。"""
        act = ctx.act
        cid = _actor_of(step)
        name = ctx.name(cid)
        content = self._render_turn(turn.action, turn.dialogue)
        if content:
            seq = self._post(act, step.channel_id, MessageKind.ACTION, cid, content)
            if turn.action.strip():
                self._events.append(
                    Event(
                        description=f"{name}{turn.action.strip()}",
                        channel_id=step.channel_id,
                        act_id=act.id,
                        seq=seq,
                        character_id=cid,
                    )
                )
        if isinstance(turn, PlayerTurn):
            if turn.attempt.strip() and ctx.channel.effective_permissions().adjudication:
                adjudicate = Step(
                    kind=StepKind.ADJUDICATE,
                    channel_id=step.channel_id,
                    character_id=cid,
                    text=turn.attempt.strip(),
                )
                act.queue.insert(1, adjudicate)  # 紧跟在这一轮之后
            if turn.ooc.strip() and ctx.channel.effective_permissions().ooc:
                cast = [s.character_id for s in self._actor_seats(ctx.channel)]
                sub = self._sub_channel(ctx, SubChannelKind.OOC, members=cast)
                self._post(act, sub.id, MessageKind.OOC, cid, turn.ooc.strip())

    async def _adjudicate(self, ctx: _Ctx, step: Step) -> None:
        """裁定职能：模型定检定项与难度，代码掷骰。过程只进裁定子 channel，结果公开。"""
        act = ctx.act
        cid = _actor_of(step)
        profile = ctx.characters[cid]
        agent = build_adjudicator_agent(ctx.model)
        prompt = (
            f"【GM 设下的障碍】\n{act.direction}\n\n"
            f"【设定】\n{self._fact_lines(self._author_facts(ctx))}\n\n"
            f"【尝试者】{profile.name}：{profile.persona}\n"
            f"【尝试】{step.text}"
        )
        result = await agent.run(prompt)
        ctx.usage.incr(result.usage)
        difficulty = max(2, min(30, result.output.difficulty))
        skill = result.output.skill.strip() or "检定"
        roll = random.Random(f"{act.id}:{act.next_seq}").randint(1, 20)  # noqa: S311 — 骰子，可复现即可
        outcome = "成功" if roll >= difficulty else "失败"
        sub = self._sub_channel(ctx, SubChannelKind.ADJUDICATION, members=[])
        self._post(
            act,
            sub.id,
            MessageKind.ADJUDICATION,
            cid,
            f"{profile.name}：{step.text}｜{skill} · 难度 {difficulty} · 掷出 {roll} → {outcome}",
        )
        seq = self._post(
            act,
            step.channel_id,
            MessageKind.ADJUDICATION,
            cid,
            f"{profile.name}尝试{step.text}——{outcome}",
        )
        self._events.append(
            Event(
                description=f"{profile.name}尝试{step.text}，{outcome}",
                channel_id=step.channel_id,
                act_id=act.id,
                seq=seq,
                character_id=cid,
            )
        )

    def _close(self, ctx: _Ctx, step: Step) -> None:
        """关闭子 channel：向主公屏投递降级摘要。受限生成——只填「谁 + 在哪 + 什么类别的动作」，
        模板化、不看内容（§6.4）。这是全系统唯一刻意跨越可见性边界的通道。"""
        sub = self._channels.get_channel(step.channel_id)
        if sub is None:
            return
        self._channels.save_channel(sub.model_copy(update={"closed": True}))
        self._post(ctx.act, ctx.channel.id, MessageKind.DOWNGRADED_SUMMARY, None, self.downgraded_summary(ctx, sub))

    @staticmethod
    def downgraded_summary(ctx: _Ctx, sub: Channel) -> str:
        names = [ctx.name(cid) for cid in sub.member_character_ids]
        who = "与".join(names) if len(names) == 2 else "、".join(names[:-1]) + "与" + names[-1]
        where = f"在{sub.location}" if sub.location else ""
        return f"{who}{where}私下交谈了片刻。"

    async def _summarize(self, ctx: _Ctx) -> None:
        act = ctx.act
        facts = self._author_facts(ctx)
        agent = build_summarizer_agent(ctx.model, trpg=ctx.trpg)
        transcript = self._author_act_lines(ctx, include_ooc=False)
        prompt = (
            f"【本幕{'障碍' if ctx.trpg else '方向'}】\n{act.direction}\n\n"
            f"【既有设定（编号）】\n{self._fact_lines(facts, numbered=True)}\n\n"
            "【本幕记录（全部场景，作者视图）】\n" + ("\n".join(transcript) or "（无内容）")
        )
        result = await agent.run(prompt)
        ctx.usage.incr(result.usage)
        output = result.output

        def fact_at(index: int) -> Fact | None:
            return facts[index - 1] if 1 <= index <= len(facts) else None

        known = {f.statement for f in facts}
        candidates: list[Fact] = []
        conflicts: dict[str, str] = {}
        for c in output.fact_candidates:
            statement = c.statement.strip()
            if not statement or statement in known:
                continue
            known.add(statement)
            fact = Fact(
                statement=statement,
                world_id=ctx.channel.world_id,
                origin=Origin.ACTOR,  # 从演出里抽出来的：归属看出处，默认只属于这次（§7.1 闸二）
                channel_id=ctx.channel.id,
                born_act_id=act.id,
            )
            candidates.append(fact)
            contradicted = fact_at(c.contradicts)
            if contradicted:
                conflicts[fact.id] = contradicted.id
        terminations: list[TerminationCandidate] = []
        for t in output.terminations:
            target = fact_at(t.fact)
            if target and all(x.fact_id != target.id for x in terminations):
                terminations.append(TerminationCandidate(fact_id=target.id, reason=t.reason.strip()))
        referenced = list(dict.fromkeys(f.id for i in output.referenced_facts if (f := fact_at(i))))
        act.summary = ActSummary(
            attainment=output.attainment,
            deviations=[d.strip() for d in output.deviations if d.strip()],
            fact_candidates=candidates,
            conflicts=conflicts,
            termination_candidates=terminations,
            referenced_fact_ids=referenced,
        )

    # ---- prompt 拼装 ----

    def actor_prompt(self, ctx: _Ctx, step: Step) -> str:
        """一个角色这一轮的 context：只含它的投影（P2）。"""
        cid = _actor_of(step)
        name = ctx.name(cid)
        messages = self._hydrator.hydrate(cid, ctx.channel, ctx.act.parent_act_id, draft_act_id=ctx.act.id)
        subs = self._subs(ctx)
        notes = [
            m.content
            for m in messages
            if m.kind is MessageKind.DIRECTION and m.act_id == ctx.act.id  # 只看这一幕给自己的提示
        ]
        story = [
            self._render_line(ctx, m, subs) for m in messages if m.kind not in (MessageKind.DIRECTION, MessageKind.OOC)
        ]
        ooc = [self._render_line(ctx, m, subs) for m in messages if m.kind is MessageKind.OOC]

        sections = [f"【世界设定（众所周知）】\n{self._fact_lines(self._public_facts(ctx))}"]
        if notes:
            sections.append("【导演私下给你的提示（只有你知道）】\n" + "\n".join(notes))
        sections.append("【你所见所闻的经过】\n" + ("\n".join(story[-_HISTORY_LINES:]) or "（刚刚开始）"))
        if ctx.trpg and ooc:
            sections.append("【桌外（跳出角色，同桌玩家之间）】\n" + "\n".join(ooc[-20:]))
        here = subs.get(step.channel_id)
        if here is not None and here.kind is SubChannelKind.PRIVATE:
            others = "、".join(ctx.name(m) for m in here.member_character_ids if m != cid)
            where = f"在{here.location}" if here.location else ""
            sections.append(f"【此刻】你正{where}与{others}私下交谈，其他人听不见。")
        else:
            present = "、".join(ctx.name(s.character_id) for s in self._actor_seats(ctx.channel))
            sections.append(f"【此刻】公开场合，在场的人都看得见、听得见。在场：{present}。")
        sections.append(f"现在轮到你（{name}）。给出这一轮你的动作与台词。")
        return "\n\n".join(sections)

    def _author_facts(self, ctx: _Ctx) -> list[Fact]:
        return self._wikipedia.effective_facts(ctx.channel.world_id, ctx.act.parent_act_id, draft_act_id=ctx.act.id)

    def _public_facts(self, ctx: _Ctx) -> list[Fact]:
        """角色可以知道的设定：世界层、众所周知的那部分。channel 层是作者的记录，不进角色 context。"""
        return [f for f in self._author_facts(ctx) if f.layer is Layer.WORLD and not f.secret]

    def _author_history(self, ctx: _Ctx) -> str:
        subs = self._subs(ctx)
        lines: list[str] = []
        act_ids = [*(self._timeline.lineage(ctx.act.parent_act_id) if ctx.act.parent_act_id else []), ctx.act.id]
        for act_id in act_ids:
            for m in self._screen.list_by_act(act_id):
                if m.kind not in (MessageKind.DIRECTION, MessageKind.OOC):
                    lines.append(self._render_line(ctx, m, subs))
        return "\n".join(lines[-40:]) or "（刚刚开始）"

    def _public_history(self, ctx: _Ctx) -> str:
        act_ids = [*(self._timeline.lineage(ctx.act.parent_act_id) if ctx.act.parent_act_id else []), ctx.act.id]
        lines = [
            self._render_line(ctx, m, {})
            for act_id in act_ids
            for m in self._screen.list_by_act(act_id, {ctx.channel.id})
        ]
        return "\n".join(lines[-20:]) or "（刚刚开始）"

    def _author_act_lines(self, ctx: _Ctx, *, include_ooc: bool) -> list[str]:
        subs = self._subs(ctx)
        return [
            self._render_line(ctx, m, subs)
            for m in self._screen.list_by_act(ctx.act.id)
            if include_ooc or m.kind is not MessageKind.OOC
        ]

    def _render_line(self, ctx: _Ctx, m: Message, subs: dict[str, Channel]) -> str:
        name = ctx.name(m.speaker_character_id)
        match m.kind:
            case MessageKind.NARRATION:
                body = f"【旁白】{m.content}"
            case MessageKind.DOWNGRADED_SUMMARY:
                body = f"（{m.content}）"
            case MessageKind.ADJUDICATION:
                body = f"【判定】{m.content}"
            case MessageKind.DIRECTION:
                body = f"【导演提示】{m.content}"
            case _:
                body = f"{name}：{m.content}"
        sub = subs.get(m.channel_id)
        if sub is None:
            return body
        match sub.kind:
            case SubChannelKind.PRIVATE:
                members = "、".join(ctx.name(c) for c in sub.member_character_ids)
                where = f"·{sub.location}" if sub.location else ""
                return f"[私下{where}｜{members}] {body}"
            case SubChannelKind.DIRECTOR:
                return f"[给{ctx.name(sub.member_character_ids[0])}] {body}"
            case SubChannelKind.ADJUDICATION:
                return f"[裁定过程] {m.content}"
            case SubChannelKind.OOC:
                return f"[桌外] {body}"
        return body

    @staticmethod
    def _fact_lines(facts: list[Fact], *, numbered: bool = False) -> str:
        if not facts:
            return "（暂无）"
        lines = []
        for i, f in enumerate(facts, 1):
            mark = "（仅作者可见）" if f.secret else ""
            lines.append(f"[{i}] {f.statement}{mark}" if numbered else f"- {f.statement}{mark}")
        return "\n".join(lines)

    @staticmethod
    def _render_turn(action: str, dialogue: str) -> str:
        action = action.strip()
        dialogue = dialogue.strip()
        if action and dialogue:
            return f"（{action}）{dialogue}"
        if action:
            return f"（{action}）"
        return dialogue

    # ---- 内部工具 ----

    def _context(self, act: Act) -> _Ctx:
        channel = self._require_channel(act.channel_id)
        return _Ctx(
            channel=channel,
            act=act,
            characters={c.id: c for c in self._worlds.list_characters(channel.world_id)},
            seats={s.character_id: s for s in self._channels.list_seats(channel.id)},
            trpg=channel.mode is Mode.TRPG,
        )

    def _actor_seats(self, channel: Channel) -> list[Seat]:
        return [s for s in self._channels.list_seats(channel.id) if not s.is_driver]

    @staticmethod
    def _rounds(channel_id: str, character_ids: list[str], rounds: int) -> list[Step]:
        return [
            Step(kind=StepKind.TURN, channel_id=channel_id, character_id=cid)
            for _ in range(rounds)
            for cid in character_ids
        ]

    def _subs(self, ctx: _Ctx) -> dict[str, Channel]:
        return {c.id: c for c in self._channels.list_sub_channels(ctx.channel.id)}

    def _sub_channel(self, ctx: _Ctx, kind: SubChannelKind, members: list[str]) -> Channel:
        """本幕里某类子 channel（导演指令按收令者区分）；没有就开一个，并记进当前段以便回滚。"""
        for sub in self._channels.list_sub_channels(ctx.channel.id, ctx.act.id):
            if sub.kind is kind and (kind is not SubChannelKind.DIRECTOR or sub.member_character_ids == members):
                return sub
        sub = Channel(
            world_id=ctx.channel.world_id,
            name={
                SubChannelKind.DIRECTOR: "导演指令",
                SubChannelKind.ADJUDICATION: "裁定",
                SubChannelKind.OOC: "桌外",
            }.get(kind, "私下"),
            mode=ctx.channel.mode,
            parent_id=ctx.channel.id,
            kind=kind,
            attached_act_id=ctx.act.id,
            member_character_ids=members,
        )
        self._channels.save_channel(sub)
        ctx.act.segment_channel_ids.append(sub.id)
        return sub

    def _post(self, act: Act, channel_id: str, kind: MessageKind, speaker: str | None, content: str) -> int:
        seq = act.next_seq
        self._screen.append(
            Message(
                channel_id=channel_id,
                act_id=act.id,
                seq=seq,
                kind=kind,
                speaker_character_id=speaker,
                content=content,
            )
        )
        act.next_seq += 1
        return seq

    def _record_usage(self, ctx: _Ctx) -> None:
        act = self._acts.get_act(ctx.act.id)
        if act is None:  # 整幕已回滚
            return
        usage = act.usage or ActUsage()
        act.usage = ActUsage(
            requests=usage.requests + ctx.usage.requests,
            input_tokens=usage.input_tokens + ctx.usage.input_tokens,
            output_tokens=usage.output_tokens + ctx.usage.output_tokens,
        )
        ctx.act.usage = act.usage
        self._acts.save_act(act)

    def _require_channel(self, channel_id: str) -> Channel:
        channel = self._channels.get_channel(channel_id)
        if channel is None:
            raise KeyError(channel_id)
        return channel

    def _require_draft(self, act_id: str) -> Act:
        act = self._acts.get_act(act_id)
        if act is None:
            raise KeyError(act_id)
        if act.committed:
            raise ValueError("已定稿的幕不能再加内容")
        if act.queue and act.awaiting is None and act.id not in self._busy:
            # 进程在推演中途退出留下的半截段：回滚它，这一幕回到上一段结束时的样子
            self._rollback_segment(act)
            act = self._acts.get_act(act_id)
            if act is None:
                raise KeyError(act_id)
        return act

    def _require_summary(self, act_id: str) -> tuple[Act, ActSummary]:
        act = self._acts.get_act(act_id)
        if act is None:
            raise KeyError(act_id)
        if act.summary is None:
            raise ValueError("这一幕还没有总结")
        return act, act.summary

    @contextmanager
    def _guard(self, act_id: str) -> Iterator[None]:
        if act_id in self._busy:
            raise ValueError("这一幕正在推演中")
        self._busy.add(act_id)
        try:
            yield
        finally:
            self._busy.discard(act_id)
