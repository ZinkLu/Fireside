"""内存实现。MVP 验证用，进程重启即失；接口与协议一致，可替换为 SQLite。"""

from collections.abc import Callable

from fireside_world.fact import Fact, FactTermination, Layer
from fireside_world.world import CharacterProfile, World


class InMemoryWorldRepository:
    def __init__(self) -> None:
        self._worlds: dict[str, World] = {}
        self._characters: dict[str, CharacterProfile] = {}

    def save_world(self, world: World) -> None:
        self._worlds[world.id] = world

    def get_world(self, world_id: str) -> World | None:
        return self._worlds.get(world_id)

    def list_worlds(self) -> list[World]:
        return list(self._worlds.values())

    def save_character(self, character: CharacterProfile) -> None:
        self._characters[character.id] = character

    def get_character(self, character_id: str) -> CharacterProfile | None:
        return self._characters.get(character_id)

    def list_characters(self, world_id: str) -> list[CharacterProfile]:
        return [c for c in self._characters.values() if c.world_id == world_id]


class InMemoryWikipedia:
    """设定库。lineage 由版本线注入（wikipedia 自己不理解分支，只会沿祖先链过滤）。"""

    def __init__(self, lineage: Callable[[str], list[str]]) -> None:
        self._facts: dict[str, Fact] = {}
        self._terminations: list[FactTermination] = []
        self._lineage = lineage

    def add_fact(self, fact: Fact) -> None:
        self._facts[fact.id] = fact

    def get_fact(self, fact_id: str) -> Fact | None:
        return self._facts.get(fact_id)

    def list_facts(
        self,
        world_id: str,
        layer: Layer | None = None,
        channel_id: str | None = None,
    ) -> list[Fact]:
        facts = [f for f in self._facts.values() if f.world_id == world_id]
        if layer is not None:
            facts = [f for f in facts if f.layer is layer]
        if channel_id is not None:
            facts = [f for f in facts if f.channel_id == channel_id]
        return facts

    def effective_facts(self, world_id: str, at_act_id: str, layer: Layer | None = None) -> list[Fact]:
        chain = set(self._lineage(at_act_id))
        terminated = {t.fact_id for t in self._terminations if t.act_id in chain}
        result: list[Fact] = []
        for fact in self.list_facts(world_id, layer=layer):
            if fact.born_act_id is not None and fact.born_act_id not in chain:
                continue  # 出生在别的平行线上
            if fact.id in terminated:
                continue
            result.append(fact)
        return result

    def find_conflicts(self, candidate: Fact) -> list[Fact]:
        # MVP：只做完全同文重复检测；结构化的区间重叠校验等属性图（Graph）落地后补
        return [
            f
            for f in self._facts.values()
            if f.world_id == candidate.world_id and f.statement == candidate.statement and f.id != candidate.id
        ]

    def terminate(self, fact_id: str, at_act_id: str, caused_by_event_id: str | None = None) -> FactTermination:
        termination = FactTermination(fact_id=fact_id, act_id=at_act_id, caused_by_event_id=caused_by_event_id)
        self._terminations.append(termination)
        return termination

    def promote(self, fact_id: str) -> Fact:
        fact = self._facts[fact_id]
        promoted = fact.model_copy(update={"layer": Layer.WORLD})
        self._facts[fact_id] = promoted
        return promoted
