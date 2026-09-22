"""依赖组装。MVP 全内存，进程重启即失（示例世界会在启动时重建）。"""

from fireside_channel.memory import InMemoryChannelRepository, InMemoryEventLog, InMemoryPublicScreen, LineageHydrator
from fireside_export.service import QueryExporter
from fireside_rehearsal.memory import InMemoryActRepository
from fireside_rehearsal.service import RehearsalService
from fireside_timeline.memory import InMemoryTimeline
from fireside_world.memory import InMemoryWikipedia, InMemoryWorldRepository


class Container:
    def __init__(self) -> None:
        self.worlds = InMemoryWorldRepository()
        self.channels = InMemoryChannelRepository()
        self.screen = InMemoryPublicScreen()
        self.events = InMemoryEventLog()
        self.acts = InMemoryActRepository()
        self.timeline = InMemoryTimeline(get_parent=lambda act_id: (a := self.acts.get_act(act_id)) and a.parent_act_id)
        self.wikipedia = InMemoryWikipedia(lineage=self.timeline.lineage)
        self.timeline.attach_wikipedia(self.wikipedia)
        self.hydrator = LineageHydrator(self.screen, self.timeline.lineage)
        self.rehearsal = RehearsalService(
            worlds=self.worlds,
            channels=self.channels,
            screen=self.screen,
            events=self.events,
            wikipedia=self.wikipedia,
            acts=self.acts,
            timeline=self.timeline,
            hydrator=self.hydrator,
        )
        self.exporter = QueryExporter(
            wikipedia=self.wikipedia,
            events=self.events,
            channels=self.channels,
            timeline=self.timeline,
        )
