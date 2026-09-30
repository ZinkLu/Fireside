"""依赖组装。存储由注入的 Store 决定：默认 SQLite（重启不丢），测试用内存。"""

from fireside_channel.stored import MembershipHydrator, StoredChannelRepository, StoredEventLog, StoredPublicScreen
from fireside_diagnosis import Diagnostician
from fireside_export.service import QueryExporter
from fireside_rehearsal.service import RehearsalService
from fireside_rehearsal.stored import StoredActRepository
from fireside_store import MemoryStore, Store
from fireside_timeline.stored import StoredTimeline
from fireside_world.stored import StoredWikipedia, StoredWorldRepository


class Container:
    def __init__(self, store: Store | None = None) -> None:
        store = store or MemoryStore()
        self.store = store
        self.worlds = StoredWorldRepository(store)
        self.channels = StoredChannelRepository(store)
        self.screen = StoredPublicScreen(store)
        self.events = StoredEventLog(store)
        self.acts = StoredActRepository(store)
        self.timeline = StoredTimeline(
            store, get_parent=lambda act_id: (a := self.acts.get_act(act_id)) and a.parent_act_id
        )
        self.wikipedia = StoredWikipedia(store, lineage=self.timeline.lineage)
        self.timeline.attach_wikipedia(self.wikipedia)
        self.hydrator = MembershipHydrator(self.screen, self.channels, self.timeline.lineage)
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
            worlds=self.worlds,
            wikipedia=self.wikipedia,
            events=self.events,
            channels=self.channels,
            screen=self.screen,
            acts=self.acts,
            timeline=self.timeline,
        )
        self.diagnosis = Diagnostician(
            store=store,
            worlds=self.worlds,
            wikipedia=self.wikipedia,
            channels=self.channels,
            screen=self.screen,
            events=self.events,
            acts=self.acts,
            timeline=self.timeline,
        )
        self.rehearsal.recover_interrupted()
