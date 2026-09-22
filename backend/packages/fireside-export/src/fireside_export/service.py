"""导出的查询实现：纯查询，不走 LLM（渲染层后续再加）。"""

from fireside_channel import Event
from fireside_channel.memory import InMemoryChannelRepository, InMemoryEventLog
from fireside_timeline.memory import InMemoryTimeline
from fireside_world import Fact, Layer
from fireside_world.memory import InMemoryWikipedia

from fireside_export.export import ModuleExport, ScriptExport


class QueryExporter:
    def __init__(
        self,
        *,
        wikipedia: InMemoryWikipedia,
        events: InMemoryEventLog,
        channels: InMemoryChannelRepository,
        timeline: InMemoryTimeline,
    ) -> None:
        self._wikipedia = wikipedia
        self._events = events
        self._channels = channels
        self._timeline = timeline

    def export_module(self, world_id: str) -> ModuleExport:
        """模组 = 世界层全部 fact 的出生值（无视任何分支上的终止记录）。"""
        return ModuleExport(world_id=world_id, facts=self._wikipedia.list_facts(world_id, layer=Layer.WORLD))

    def export_script(self, branch_id: str) -> ScriptExport:
        """剧本 = 世界层 fact + 该分支 lineage 上出生的 channel 层 fact + 事件序列。"""
        branch = self._timeline.get_branch(branch_id)
        if branch is None:
            raise KeyError(branch_id)
        channel = self._channels.get_channel(branch.channel_id)
        if channel is None:
            raise KeyError(branch.channel_id)
        chain = self._timeline.lineage(branch.tip_act_id) if branch.tip_act_id else []
        chain_set = set(chain)

        facts: list[Fact] = list(self._wikipedia.list_facts(channel.world_id, layer=Layer.WORLD))
        facts += [
            f
            for f in self._wikipedia.list_facts(channel.world_id, layer=Layer.CHANNEL, channel_id=channel.id)
            if f.born_act_id in chain_set
        ]

        events: list[Event] = []
        for act_id in chain:
            events.extend(self._events.list_by_act(channel.id, act_id))
        return ScriptExport(branch_id=branch_id, facts=facts, events=events)
