"""导出的查询实现：纯查询，不走 LLM。"""

from fireside_channel import Channel, Event, Message, MessageKind, Mode, SubChannelKind
from fireside_channel.stored import StoredChannelRepository, StoredEventLog, StoredPublicScreen
from fireside_rehearsal.stored import StoredActRepository
from fireside_timeline.stored import StoredTimeline
from fireside_world import Fact, Layer
from fireside_world.stored import StoredWikipedia, StoredWorldRepository

from fireside_export.export import (
    CharacterCard,
    DesignerNote,
    ModuleExport,
    SceneKind,
    ScriptAct,
    ScriptExport,
    ScriptLine,
    ScriptScene,
)


class QueryExporter:
    def __init__(
        self,
        *,
        worlds: StoredWorldRepository,
        wikipedia: StoredWikipedia,
        events: StoredEventLog,
        channels: StoredChannelRepository,
        screen: StoredPublicScreen,
        acts: StoredActRepository,
        timeline: StoredTimeline,
    ) -> None:
        self._worlds = worlds
        self._wikipedia = wikipedia
        self._events = events
        self._channels = channels
        self._screen = screen
        self._acts = acts
        self._timeline = timeline

    def export_module(self, world_id: str) -> ModuleExport:
        """模组 = 世界层全部 fact 的出生值（无视任何分支上的终止记录）。"""
        world = self._worlds.get_world(world_id)
        if world is None:
            raise KeyError(world_id)
        return ModuleExport(
            world_id=world_id,
            world_name=world.name,
            description=world.description,
            characters=self._cards(world_id),
            facts=self._wikipedia.list_facts(world_id, layer=Layer.WORLD),
        )

    def export_script(self, branch_id: str) -> ScriptExport:
        """剧本 = 世界层 fact + 该分支 lineage 上出生的 channel 层 fact + 事件序列 + 各幕记录。"""
        branch = self._timeline.get_branch(branch_id)
        if branch is None:
            raise KeyError(branch_id)
        channel = self._channels.get_channel(branch.channel_id)
        if channel is None:
            raise KeyError(branch.channel_id)
        world = self._worlds.get_world(channel.world_id)
        chain = self._timeline.lineage(branch.tip_act_id) if branch.tip_act_id else []
        chain_set = set(chain)

        facts: list[Fact] = list(self._wikipedia.list_facts(channel.world_id, layer=Layer.WORLD))
        facts += [
            f
            for f in self._wikipedia.list_facts(channel.world_id, layer=Layer.CHANNEL, channel_id=channel.id)
            if f.born_act_id in chain_set
        ]

        names = {c.id: c.name for c in self._worlds.list_characters(channel.world_id)}
        subs = {c.id: c for c in self._channels.list_sub_channels(channel.id)}
        events: list[Event] = []
        acts: list[ScriptAct] = []
        notes: list[DesignerNote] = []
        for act_id in chain:
            act = self._acts.get_act(act_id)
            if act is None:
                continue
            events.extend(self._events.list_by_act(act_id))
            messages = self._screen.list_by_act(act_id)
            notes += [
                DesignerNote(act_no=act.no, speaker=names.get(m.speaker_character_id or "", "？"), content=m.content)
                for m in messages
                if m.kind is MessageKind.OOC
            ]
            scenes = self._scenes([m for m in messages if m.kind is not MessageKind.OOC], channel, subs, names)
            acts.append(ScriptAct(no=act.no, direction=act.direction, scenes=scenes))

        return ScriptExport(
            branch_id=branch_id,
            branch_name=branch.name,
            channel_name=channel.name,
            world_name=world.name if world else "",
            trpg=channel.mode is Mode.TRPG,
            characters=self._cards(channel.world_id),
            facts=facts,
            events=events,
            acts=acts,
            designer_notes=notes,
        )

    def _cards(self, world_id: str) -> list[CharacterCard]:
        return [CharacterCard(name=c.name, persona=c.persona) for c in self._worlds.list_characters(world_id)]

    @staticmethod
    def _scenes(
        messages: list[Message],
        main: Channel,
        subs: dict[str, Channel],
        names: dict[str, str],
    ) -> list[ScriptScene]:
        """连续落在同一 channel 的消息并成一场。导演提示单独成一场放在最前（它们在幕前下达）。"""
        director = [m for m in messages if m.kind is MessageKind.DIRECTION]
        scenes: list[ScriptScene] = []
        if director:
            scenes.append(
                ScriptScene(
                    kind="director",
                    title="导演提示",
                    lines=[
                        ScriptLine(
                            kind=m.kind,
                            speaker=names.get(subs[m.channel_id].member_character_ids[0], "？")
                            if m.channel_id in subs
                            else None,
                            content=m.content,
                        )
                        for m in director
                    ],
                )
            )
        current: ScriptScene | None = None
        current_channel = ""
        for m in messages:
            if m.kind is MessageKind.DIRECTION:
                continue
            if current is None or m.channel_id != current_channel:
                current = ScriptScene(
                    kind=_scene_kind(m.channel_id, main, subs), title=_scene_title(m, main, subs, names)
                )
                current_channel = m.channel_id
                scenes.append(current)
            current.lines.append(
                ScriptLine(
                    kind=m.kind,
                    speaker=names.get(m.speaker_character_id or "") if m.speaker_character_id else None,
                    content=m.content,
                )
            )
        return scenes


def _scene_kind(channel_id: str, main: Channel, subs: dict[str, Channel]) -> SceneKind:
    sub = subs.get(channel_id)
    if channel_id == main.id or sub is None:
        return "public"
    if sub.kind is SubChannelKind.ADJUDICATION:
        return "adjudication"
    return "private"


def _scene_title(m: Message, main: Channel, subs: dict[str, Channel], names: dict[str, str]) -> str:
    sub = subs.get(m.channel_id)
    if m.channel_id == main.id or sub is None:
        return "公开"
    if sub.kind is SubChannelKind.ADJUDICATION:
        return "裁定过程（GM notes）"
    members = "、".join(names.get(c, "？") for c in sub.member_character_ids)
    where = f"·{sub.location}" if sub.location else ""
    return f"私下{where}｜{members}"
