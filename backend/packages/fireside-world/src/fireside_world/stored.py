"""建在 fireside_store 集合上的实现。内存 / SQLite 由注入的 Store 决定，逻辑只有这一份。"""

from collections.abc import Callable

from fireside_store import Store

from fireside_world.fact import Fact, FactTermination, Layer
from fireside_world.world import CharacterProfile, World


class StoredWorldRepository:
    def __init__(self, store: Store) -> None:
        self._worlds = store.collection("worlds", World)
        self._characters = store.collection("characters", CharacterProfile)

    def save_world(self, world: World) -> None:
        self._worlds.put(world)

    def get_world(self, world_id: str) -> World | None:
        return self._worlds.get(world_id)

    def list_worlds(self) -> list[World]:
        return self._worlds.values()

    def save_character(self, character: CharacterProfile) -> None:
        self._characters.put(character)

    def get_character(self, character_id: str) -> CharacterProfile | None:
        return self._characters.get(character_id)

    def list_characters(self, world_id: str) -> list[CharacterProfile]:
        return [c for c in self._characters if c.world_id == world_id]

    def delete_character(self, character_id: str) -> None:
        self._characters.delete(character_id)


class StoredWikipedia:
    """设定库。lineage 由版本线注入（wikipedia 自己不理解分支，只会沿祖先链过滤）。"""

    def __init__(self, store: Store, lineage: Callable[[str], list[str]]) -> None:
        self._facts = store.collection("facts", Fact)
        self._terminations = store.collection("fact_terminations", FactTermination)
        self._lineage = lineage

    def add_fact(self, fact: Fact) -> None:
        self._facts.put(fact)

    def get_fact(self, fact_id: str) -> Fact | None:
        return self._facts.get(fact_id)

    def list_facts(
        self,
        world_id: str,
        layer: Layer | None = None,
        channel_id: str | None = None,
    ) -> list[Fact]:
        facts = [f for f in self._facts if f.world_id == world_id]
        if layer is not None:
            facts = [f for f in facts if f.layer is layer]
        if channel_id is not None:
            facts = [f for f in facts if f.channel_id == channel_id]
        return facts

    def effective_facts(
        self,
        world_id: str,
        at_act_id: str | None,
        layer: Layer | None = None,
        draft_act_id: str | None = None,
    ) -> list[Fact]:
        chain = set(self._lineage(at_act_id)) if at_act_id else set()
        if draft_act_id:
            chain.add(draft_act_id)
        terminated = {t.fact_id for t in self._terminations if t.act_id in chain}
        result: list[Fact] = []
        for fact in self.list_facts(world_id, layer=layer):
            if fact.layer is Layer.CHANNEL and fact.born_act_id not in chain:
                continue  # 出生在别的平行线上
            if fact.id in terminated:
                continue
            result.append(fact)
        return result

    def find_conflicts(self, candidate: Fact) -> list[Fact]:
        return [
            f
            for f in self._facts
            if f.world_id == candidate.world_id and f.statement == candidate.statement and f.id != candidate.id
        ]

    def terminate(self, fact_id: str, at_act_id: str, caused_by_event_id: str | None = None) -> FactTermination:
        existing = next((t for t in self._terminations if t.fact_id == fact_id and t.act_id == at_act_id), None)
        if existing:
            return existing
        termination = FactTermination(fact_id=fact_id, act_id=at_act_id, caused_by_event_id=caused_by_event_id)
        self._terminations.put(termination)
        return termination

    def terminations_at(self, act_id: str) -> list[FactTermination]:
        return [t for t in self._terminations if t.act_id == act_id]

    def discard_born_in(self, act_id: str) -> None:
        self._facts.delete_where(lambda f: f.born_act_id == act_id)
        self._terminations.delete_where(lambda t: t.act_id == act_id)

    def revise(self, fact_id: str, *, statement: str | None = None, secret: bool | None = None) -> Fact:
        fact = self._facts.get(fact_id)
        if fact is None:
            raise KeyError(fact_id)
        update: dict[str, object] = {}
        if statement is not None and statement != fact.statement:
            if fact.born_act_id is not None:
                raise ValueError("幕里跑出来的设定是那一幕的记录，不能改写；可以改它是否众所周知")
            update["statement"] = statement
        if secret is not None:
            update["secret"] = secret
        revised = fact.model_copy(update=update)
        self._facts.put(revised)
        return revised

    def remove(self, fact_id: str) -> None:
        fact = self._facts.get(fact_id)
        if fact is None:
            return
        if fact.born_act_id is not None:
            raise ValueError("幕里跑出来的设定随那一幕存在，不能单独删除")
        self._facts.delete(fact_id)
        self._terminations.delete_where(lambda t: t.fact_id == fact_id)

    def promote(self, fact_id: str) -> Fact:
        fact = self._facts.get(fact_id)
        if fact is None:
            raise KeyError(fact_id)
        promoted = fact.model_copy(update={"layer": Layer.WORLD})
        self._facts.put(promoted)
        return promoted
