"""推演循环的 MVP 实现（ActRunner）。

一幕的流程：开草稿幕（parent = 分支 tip）→ 各角色实例按席位顺序轮流演出
（每轮一人一条）→ 总结三项 → 返回草稿；定稿 / 弃掉是驱动席的显式动作。

MVP 简化（后续实装子 channel 时移除）：
- 方向对所有角色可见（真·导演指令应per角色、互不可见）
- 无旁白 agent，无裁定
"""

from fireside_channel import Channel, Event, Message, MessageKind
from fireside_channel.memory import InMemoryChannelRepository, InMemoryEventLog, InMemoryPublicScreen, LineageHydrator
from fireside_timeline.memory import InMemoryTimeline
from fireside_world import CharacterProfile, Fact, Origin
from fireside_world.memory import InMemoryWikipedia, InMemoryWorldRepository

from fireside_rehearsal.act import Act, ActSummary
from fireside_rehearsal.agents import build_actor_agent, build_summarizer_agent
from fireside_rehearsal.memory import InMemoryActRepository


class RehearsalService:
    def __init__(
        self,
        *,
        worlds: InMemoryWorldRepository,
        channels: InMemoryChannelRepository,
        screen: InMemoryPublicScreen,
        events: InMemoryEventLog,
        wikipedia: InMemoryWikipedia,
        acts: InMemoryActRepository,
        timeline: InMemoryTimeline,
        hydrator: LineageHydrator,
    ) -> None:
        self._worlds = worlds
        self._channels = channels
        self._screen = screen
        self._events = events
        self._wikipedia = wikipedia
        self._acts = acts
        self._timeline = timeline
        self._hydrator = hydrator

    # ---- 查询 ----

    def draft_for(self, branch_id: str) -> Act | None:
        """当前线上尚未定稿的草稿幕（挂在 tip 之下）。"""
        branch = self._timeline.get_branch(branch_id)
        if branch is None:
            return None
        drafts = [a for a in self._acts.list_children(branch.tip_act_id, branch.channel_id) if not a.committed]
        return drafts[-1] if drafts else None

    # ---- 推演 ----

    async def run_act(self, branch_id: str, direction: str, model: str | None = None, rounds: int = 2) -> Act:
        branch = self._timeline.get_branch(branch_id)
        if branch is None:
            raise KeyError(branch_id)
        channel = self._channels.get_channel(branch.channel_id)
        if channel is None:
            raise KeyError(branch.channel_id)
        if self.draft_for(branch_id) is not None:
            raise ValueError("这条线上有未定稿的一幕，请先定稿或弃掉")

        tip = branch.tip_act_id
        no = len(self._timeline.lineage(tip)) + 1 if tip else 1
        act = Act(channel_id=channel.id, parent_act_id=tip, no=no, direction=direction)
        self._acts.save_act(act)

        characters = {c.id: c for c in self._worlds.list_characters(channel.world_id)}
        actor_seats = [s for s in self._channels.list_seats(channel.id) if not s.is_driver]
        facts = (
            self._wikipedia.effective_facts(channel.world_id, tip)
            if tip
            else self._wikipedia.list_facts(channel.world_id)
        )

        seq = 0
        transcript: list[str] = []
        if tip and actor_seats:
            first = characters[actor_seats[0].character_id]
            for m in self._hydrator.hydrate(first, channel, tip):
                transcript.append(self._render_line(m, characters))

        act_lines: list[str] = []
        for _ in range(rounds):
            for seat in actor_seats:
                profile = characters[seat.character_id]
                agent = build_actor_agent(profile, model)
                prompt = self._actor_prompt(profile, direction, facts, transcript + act_lines)
                result = await agent.run(prompt)
                turn = result.output
                content = self._render_turn(turn.action, turn.dialogue)
                if not content:
                    continue
                message = Message(
                    channel_id=channel.id,
                    act_id=act.id,
                    seq=seq,
                    kind=MessageKind.ACTION,
                    speaker_character_id=profile.id,
                    content=content,
                )
                self._screen.append(message)
                act_lines.append(f"{profile.name}：{content}")
                seq += 1
                if turn.action:
                    self._events.append(
                        Event(
                            description=f"{profile.name}{turn.action}",
                            channel_id=channel.id,
                            act_id=act.id,
                            character_id=profile.id,
                        )
                    )

        act.summary = await self._summarize(channel, act, direction, act_lines, model)
        self._acts.save_act(act)
        return act

    def commit_act(self, branch_id: str, act_id: str) -> Act:
        act = self._acts.get_act(act_id)
        if act is None:
            raise KeyError(act_id)
        self._timeline.commit(branch_id, act_id)
        act.committed = True
        self._acts.save_act(act)
        return act

    def discard_draft(self, act_id: str) -> None:
        act = self._acts.get_act(act_id)
        if act is None:
            return
        if act.committed:
            raise ValueError("已定稿的幕不可弃")
        self._screen.delete_by_act(act_id)
        self._events.delete_by_act(act_id)
        self._acts.delete_act(act_id)

    # ---- 内部 ----

    async def _summarize(
        self,
        channel: Channel,
        act: Act,
        direction: str,
        act_lines: list[str],
        model: str | None,
    ) -> ActSummary:
        agent = build_summarizer_agent(model)
        prompt = f"【本幕方向】\n{direction}\n\n【本幕公屏记录】\n" + ("\n".join(act_lines) or "（无内容）")
        result = await agent.run(prompt)
        output = result.output
        candidates = [
            Fact(
                statement=s,
                world_id=channel.world_id,
                origin=Origin.ACTOR,
                channel_id=channel.id,
                born_act_id=act.id,
            )
            for s in output.fact_candidates
        ]
        return ActSummary(
            attainment=output.attainment,
            deviations=output.deviations,
            fact_candidates=candidates,
        )

    def _actor_prompt(
        self,
        profile: CharacterProfile,
        direction: str,
        facts: list[Fact],
        transcript: list[str],
    ) -> str:
        fact_lines = "\n".join(f"- {f.statement}" for f in facts) or "（暂无）"
        history = "\n".join(transcript[-60:]) or "（本场刚刚开始）"
        return (
            f"【世界设定】\n{fact_lines}\n\n"
            f"【本幕方向（驱动席意图）】\n{direction}\n\n"
            f"【公屏记录】\n{history}\n\n"
            f"现在轮到你（{profile.name}）。给出这一轮你的动作与台词。"
        )

    @staticmethod
    def _render_turn(action: str, dialogue: str) -> str:
        action = action.strip()
        dialogue = dialogue.strip()
        if action and dialogue:
            return f"（{action}）{dialogue}"
        if action:
            return f"（{action}）"
        return dialogue

    @staticmethod
    def _render_line(message: Message, characters: dict[str, CharacterProfile]) -> str:
        speaker = characters.get(message.speaker_character_id or "")
        name = speaker.name if speaker else "旁白"
        return f"{name}：{message.content}"
