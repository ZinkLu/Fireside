"""HydrationService（06-memory.md §3.2 / §4）：hydrate、estimate（零模型调用）、prewarm。

- 事件**只**经 ``ChannelQueryService.visible_events`` 读取（INV-1）；
- 设定只经 ``WorldQueryService.facts_known_on_lineage``（knowledge 过滤，AC-MEM-07）；
- 服务对象构造后不可变，只持有注入的端口（IoC 字段）；派生物全部经 ``CacheStore``（INV-2 / INV-7）；
- 全部 ``async``，在只读路径上调用（不加 ``@transaction``）：缓存写入由 ``CacheStore`` 自己的短事务完成；
  模型调用不得发生在写事务内（CONVENTIONS §3），在写事务里调用会记 warning（网关随后会拒绝模型调用）。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import ActId, ChannelId, EntityId, FactId, SeatId, WorldId

from fireside_memory.config import MemoryConfig
from fireside_memory.domain.budget import Budget, fill_budget
from fireside_memory.domain.context import (
    FactView,
    HydratedContext,
    HydrationEstimate,
    HydrationMeta,
    MemoryBlock,
    ProfileBlock,
    Retrieval,
)
from fireside_memory.domain.keys import CompactKey, DistillKey, EmbedKey, MonologueKey
from fireside_memory.domain.ports import (
    ActReader,
    CacheStore,
    ChannelReader,
    Compactor,
    Distiller,
    Embedder,
    EntityReader,
    FactRetrievalIndex,
    Monologuer,
    SeatReader,
    TokenCounter,
)
from fireside_memory.domain.retrieval import (
    cosine,
    is_own,
    lexical_scores,
    rank_history_events,
    rank_known_facts,
    select_history_recall,
)
from fireside_memory.domain.segment import INNER_MONOLOGUE, EventView, Segment, inner_tail, segmentize

if TYPE_CHECKING:
    from fireside_channel.application.queries import ChannelQueryService
    from fireside_channel.domain.model import Channel, Event
    from fireside_llm import CallContext
    from fireside_world.application.queries import WorldQueryService
    from fireside_world.domain.model import Entity, Fact

logger = logging.getLogger(__name__)

SCOPE_LABELS = {"main": "公开", "private": "私下", "director": "幕前指令", "adjudication": "裁定", "ooc": "桌外"}
BELIEF_PREDICATE = "believes"


@dataclass
class _Stats:
    """单次调用内的计数器（局部对象，不跨调用）。"""

    hits: int = 0
    misses: int = 0
    calls: int = 0


@dataclass(frozen=True, kw_only=True)
class _Inputs:
    seat_id: SeatId
    channel_id: ChannelId
    world_id: WorldId
    entity_id: EntityId
    act_id: ActId
    profile: ProfileBlock
    initial_beliefs: tuple[str, ...]
    lineage: tuple[ActId, ...]
    depth: dict[ActId, int]
    draft_acts: frozenset[ActId]
    facts: tuple[FactView, ...]
    events: tuple[EventView, ...]
    current: tuple[EventView, ...]
    segments: tuple[Segment, ...]
    inner: tuple[EventView, ...] = ()
    entity_names: Mapping[EntityId, str] = field(default_factory=dict)


def _warn_if_write_transaction(what: str) -> None:
    """模型调用不得发生在写事务内（CONVENTIONS §3）；缓存写入也会并入调用方的写事务。"""
    if write_transaction.get():
        logger.warning("%s called inside a write transaction; call it on the read path (no @transaction)", what)


def _profile_block(entity: Entity) -> ProfileBlock:
    """角色视图的档案（不含 play_notes / sheet）。"""
    prof = entity.profile
    return ProfileBlock(
        entity_id=entity.id,
        name=entity.name,
        aliases=tuple(entity.aliases),
        persona=prof.persona if prof else "",
        voice=prof.voice if prof else "",
        motivation=prof.motivation if prof else "",
    )


def _fact_view(f: Fact, born_depth: Mapping[ActId, int]) -> FactView:
    return FactView(
        id=f.id,
        statement=f.statement,
        structured=f.structured,
        born_act_id=f.born_act_id,
        born_depth=born_depth.get(f.born_act_id) if f.born_act_id else None,
    )


def _event_view(e: Event, names: Mapping[SeatId, str], driver_label: str) -> EventView:
    if e.author.kind == "seat":
        speaker: str | None = names.get(e.author.seat_id, "某人") if e.author.seat_id else "某人"
    elif e.author.kind == "driver":
        speaker = driver_label
    else:
        speaker = None
    return EventView(
        id=e.id,
        act_id=e.act_id,
        seq=e.seq,
        kind=e.kind,
        text=e.content.text,
        sub_channel_id=e.sub_channel_id,
        sub_channel_kind=e.sub_channel_kind,
        author_kind=e.author.kind,
        author_seat_id=e.author.seat_id,
        speaker=speaker,
        structured=e.content.structured,
    )


class HydrationService(BaseService):
    """hydrate / estimate / prewarm。模型端口（蒸馏 / 独白 / 压缩 / 嵌入 / 计数）由组合根绑定：
    生产用 ``llm_adapters`` 里的网关实现，测试用确定性替身。嵌入只在 ``config.retrieval == "embedding"`` 时使用。
    """

    config: MemoryConfig
    cache_store: CacheStore
    distiller: Distiller
    monologuer: Monologuer
    compactor: Compactor
    embedder: Embedder
    token_counter: TokenCounter
    memory_index: FactRetrievalIndex
    seats: SeatReader
    channels: ChannelReader
    acts: ActReader
    entities: EntityReader
    channel_queries: ChannelQueryService
    world_queries: WorldQueryService

    # ------------------------------------------------------------------ 读取
    async def _visible_events(
        self, seat_id: SeatId, lineage: Sequence[ActId], upto: tuple[ActId, int] | None
    ) -> list[Event]:
        """INV-1：事件的唯一入口。"""
        return await self.channel_queries.visible_events(seat_id, lineage, upto)

    async def _known_facts(
        self, world_id: WorldId, channel_id: ChannelId, lineage: Sequence[ActId], entity_id: EntityId
    ) -> list[Fact]:
        """AC-MEM-07：设定只经 knowledge 过滤后的查询。"""
        return await self.world_queries.facts_known_on_lineage(world_id, channel_id, lineage, entity_id)

    async def _resolve(self, seat_id: SeatId, act_id: ActId) -> tuple[Channel, Entity]:
        """校验席位 / 幕 / 剧本 / 人物的对应关系，返回剧本与人物。"""
        seat = await self.seats.get(seat_id)
        if seat is None:
            raise NotFound("seat", seat_id)
        if seat.role == "driver" or not seat.entity_id:
            raise ValueError(f"seat {seat_id} is the driver seat; use the author-view digest instead of hydrate")
        act = await self.acts.get(act_id)
        if act is None:
            raise NotFound("act", act_id)
        if act.channel_id != seat.channel_id:
            raise ValidationError("这个席位不属于这一幕所在的剧本", {"seat_id": seat_id, "act_id": act_id})
        channel = await self.channels.get(seat.channel_id)
        if channel is None:
            raise NotFound("channel", seat.channel_id)
        entity = await self.entities.get(seat.entity_id)
        if entity is None:
            raise NotFound("entity", seat.entity_id)
        return channel, entity

    async def _load(self, seat_id: SeatId, act_id: ActId, upto_seq: int | None) -> _Inputs:
        channel, entity = await self._resolve(seat_id, act_id)
        prof = entity.profile
        acts = list(await self.acts.lineage(act_id))
        lineage = tuple(a.id for a in acts)
        depth = {a.id: a.depth for a in acts}
        drafts = frozenset(a.id for a in acts if a.status != "committed")

        raw_facts = await self._known_facts(channel.world_id, channel.id, lineage, entity.id)
        born_ids = [f.born_act_id for f in raw_facts if f.born_act_id and f.born_act_id not in depth]
        born_depth = dict(depth)
        if born_ids:
            born_depth.update(await self.acts.depth_of(born_ids))
        facts = tuple(_fact_view(f, born_depth) for f in sorted(raw_facts, key=lambda x: x.id))

        upto = (act_id, upto_seq) if upto_seq is not None else None
        raw_events = await self._visible_events(seat_id, lineage, upto)  # INV-1：唯一事件入口
        ents = {e.id: e.name for e in await self.entities.list(channel.world_id, include_archived=True)}
        names = {s.id: ents.get(s.entity_id, "某人") for s in await self.seats.by_channel(channel.id) if s.entity_id}
        driver_label = channel.permissions.driver_label
        all_events = tuple(_event_view(e, names, driver_label) for e in raw_events)
        # 内心独白（20-agents.md §5）：只属于本角色，不进段（不破坏 D-017 的按段共享），单独成块
        inner = tuple(e for e in all_events if e.kind == INNER_MONOLOGUE and e.author_seat_id == seat_id)
        events = tuple(e for e in all_events if e.kind != INNER_MONOLOGUE)
        current = tuple(e for e in events if e.act_id == act_id)
        past = [e for e in events if e.act_id != act_id]
        segments = tuple(segmentize(past, lineage))
        logger.debug(
            "hydrate inputs seat=%s act=%s lineage=%d facts=%d events=%d current=%d segments=%d",
            seat_id,
            act_id,
            len(lineage),
            len(facts),
            len(events),
            len(current),
            len(segments),
        )
        return _Inputs(
            seat_id=seat_id,
            channel_id=channel.id,
            world_id=channel.world_id,
            entity_id=entity.id,
            act_id=act_id,
            profile=_profile_block(entity),
            initial_beliefs=tuple(prof.initial_beliefs) if prof else (),
            lineage=lineage,
            depth=depth,
            draft_acts=drafts,
            facts=facts,
            events=events,
            current=current,
            segments=segments,
            inner=inner,
            entity_names=ents,
        )

    # ------------------------------------------------------------------ 缓存辅助
    async def _cache_get(self, key: str) -> str | None:
        try:
            return await self.cache_store.get(key)
        except Exception:  # noqa: BLE001 - 缓存不可用时退化为重算
            logger.warning("cache get failed key=%s; recomputing", key, exc_info=True)
            return None

    async def _cache_put(self, key: str, value: str, act_id: ActId | None) -> None:
        try:
            await self.cache_store.put(key, value, act_id)
        except Exception:  # noqa: BLE001 - 缓存写入是尽力而为
            logger.warning("cache put failed key=%s; continuing without caching", key, exc_info=True)

    def _distill_key(self, seg: Segment, inp: _Inputs, attribution: CallContext | None) -> DistillKey:
        return DistillKey.for_segment(
            seg,
            model_id=self.distiller.model_for(attribution),
            prompt_version=self.distiller.prompt_version,
            act_is_draft=seg.act_id in inp.draft_acts,
        )

    def _monologue_key(self, dkey: DistillKey, entity_id: EntityId, attribution: CallContext | None) -> MonologueKey:
        return MonologueKey(
            distill=dkey,
            entity_id=entity_id,
            model_id=self.monologuer.model_for(attribution),
            prompt_version=self.monologuer.prompt_version,
        )

    async def _segment_block(
        self, seg: Segment, inp: _Inputs, attribution: CallContext | None, stats: _Stats
    ) -> MemoryBlock:
        dkey = self._distill_key(seg, inp, attribution)
        dk = dkey.to_str()
        distilled = await self._cache_get(dk)
        if distilled is None:
            stats.misses += 1
            stats.calls += 1
            distilled = await self.distiller.distill(seg, attribution)
            await self._cache_put(dk, distilled, seg.act_id)
            logger.debug("distilled segment act=%s sub=%s", seg.act_id, seg.sub_channel_id)
        else:
            stats.hits += 1
        mk = self._monologue_key(dkey, inp.entity_id, attribution).to_str()
        mono = await self._cache_get(mk)
        if mono is None:
            stats.misses += 1
            stats.calls += 1
            mono = await self.monologuer.rewrite(distilled, inp.profile, attribution)
            await self._cache_put(mk, mono, seg.act_id)
        else:
            stats.hits += 1
        return MemoryBlock(
            act_id=seg.act_id,
            act_depth=inp.depth.get(seg.act_id, 0),
            scope_label=SCOPE_LABELS.get(seg.kind, "公开"),
            text=mono,
            form="monologue",
            sub_channel_id=seg.sub_channel_id,
            distilled=distilled,
        )

    async def _compact_blocks(
        self, blocks: Sequence[MemoryBlock], inp: _Inputs, attribution: CallContext | None, stats: _Stats
    ) -> MemoryBlock:
        texts = [b.as_text() for b in blocks]
        first, last = blocks[0], blocks[-1]
        last_act = last.last_act_id or last.act_id
        last_depth = last.last_act_depth if last.last_act_depth is not None else last.act_depth
        key = CompactKey.for_texts(
            inp.entity_id,
            first.act_id,
            last_act,
            texts,
            model_id=self.compactor.model_for(attribution),
            prompt_version=self.compactor.prompt_version,
        ).to_str()
        text = await self._cache_get(key)
        if text is None:
            stats.misses += 1
            stats.calls += 1
            text = await self.compactor.compact(texts, inp.profile, attribution)
            await self._cache_put(key, text, first.act_id)
        else:
            stats.hits += 1
        return MemoryBlock(
            act_id=first.act_id,
            act_depth=first.act_depth,
            scope_label="回忆",
            text=text,
            form="compacted",
            last_act_id=last_act,
            last_act_depth=last_depth,
        )

    async def _compact_current(
        self, events: Sequence[EventView], inp: _Inputs, attribution: CallContext | None, stats: _Stats
    ) -> MemoryBlock:
        texts = [e.line() for e in events]
        key = CompactKey.for_texts(
            inp.entity_id,
            inp.act_id,
            inp.act_id,
            texts,
            model_id=self.compactor.model_for(attribution),
            prompt_version=self.compactor.prompt_version,
        ).to_str()
        text = await self._cache_get(key)
        if text is None:
            stats.misses += 1
            stats.calls += 1
            text = await self.compactor.compact(texts, inp.profile, attribution)
            await self._cache_put(key, text, inp.act_id)
        else:
            stats.hits += 1
        return MemoryBlock(
            act_id=inp.act_id,
            act_depth=inp.depth.get(inp.act_id, 0),
            scope_label="本幕稍早",
            text=text,
            form="compacted",
        )

    # ------------------------------------------------------------------ 信念与检索
    @staticmethod
    def _beliefs(inp: _Inputs) -> tuple[tuple[str, ...], frozenset[FactId]]:
        out: list[str] = list(inp.initial_beliefs)
        names = inp.entity_names
        for e in inp.events:
            t = e.structured
            if t and t.predicate == BELIEF_PREDICATE and t.subject == inp.entity_id:
                out.append(t.object_literal or (names.get(t.object_entity, "") if t.object_entity else "") or e.text)
        belief_fact_ids: set[FactId] = set()
        for f in inp.facts:
            t = f.structured
            if t and t.predicate == BELIEF_PREDICATE and t.subject == inp.entity_id:
                out.append(f.statement)
                belief_fact_ids.add(f.id)
        return tuple(dict.fromkeys(b for b in out if b)), frozenset(belief_fact_ids)

    def _query_text(self, inp: _Inputs, blocks: Sequence[MemoryBlock]) -> str:
        n = self.config.query_recent_events
        recent = inp.current[-n:] if n else ()
        tail = "\n".join(e.text for e in recent) if recent else (blocks[-1].text if blocks else "")
        return f"{inp.profile.motivation}\n{tail}".strip()

    async def _embed_scores(
        self, query: str, facts: Sequence[FactView], attribution: CallContext | None, stats: _Stats
    ) -> dict[FactId, float] | None:
        emb = self.embedder
        if self.config.retrieval != "embedding" or not facts:
            return None
        try:
            model = emb.model_for(attribution)
            texts = [query, *(f.statement for f in facts)]
            vecs: dict[str, list[float]] = {}
            missing: list[str] = []
            keys = {t: EmbedKey.for_text(t, model).to_str() for t in dict.fromkeys(texts)}
            cached: Mapping[str, str]
            try:
                cached = await self.cache_store.get_many(list(keys.values()))
            except Exception:  # noqa: BLE001 - 缓存故障时重新计算向量，不影响已知集合
                logger.warning("embedding cache batch read failed; recomputing", exc_info=True)
                cached = {}
            for t in dict.fromkeys(texts):
                raw = cached.get(keys[t])
                if raw is None:
                    missing.append(t)
                else:
                    vecs[t] = json.loads(raw)
                    stats.hits += 1
            if missing:
                stats.misses += len(missing)
                stats.calls += 1
                got = await emb.embed(missing, attribution)
                for t, v in zip(missing, got, strict=True):
                    vecs[t] = list(v)
                try:
                    await self.cache_store.put_many({keys[t]: json.dumps(vecs[t]) for t in missing})
                except Exception:  # noqa: BLE001 - 派生缓存可重算
                    logger.warning("embedding cache batch write failed", exc_info=True)
            q = vecs[query]
            try:
                indexed = await self.memory_index.vector_scores(
                    q, {f.id: vecs[f.statement] for f in facts}, self.config.retrieval_top_k
                )
            except Exception:  # noqa: BLE001 - 可选 native 扩展失效仍可使用已有向量
                logger.warning("native vector index unavailable; using cosine", exc_info=True)
                indexed = None
            return dict(indexed) if indexed is not None else {f.id: 1.0 + cosine(q, vecs[f.statement]) for f in facts}
        except Exception:  # noqa: BLE001 - 嵌入不可用 → 词法回退（§6）
            logger.warning("embedding retrieval failed; falling back to lexical", exc_info=True)
            return None

    # ------------------------------------------------------------------ 公开 API
    async def hydrate(
        self,
        seat_id: SeatId,
        act_id: ActId,
        upto_seq: int | None,
        budget: Budget,
        attribution: CallContext | None,
    ) -> HydratedContext:
        logger.info("hydrate seat=%s act=%s upto=%s window=%d", seat_id, act_id, upto_seq, budget.context_window)
        _warn_if_write_transaction("hydrate")
        inp = await self._load(seat_id, act_id, upto_seq)
        stats = _Stats()
        blocks: list[MemoryBlock] = []
        for seg in inp.segments:  # 顺序执行：键与统计确定，同段不会并发重复蒸馏
            blocks.append(await self._segment_block(seg, inp, attribution, stats))
        beliefs, belief_ids = self._beliefs(inp)
        facts = [f for f in inp.facts if f.id not in belief_ids]
        query = self._query_text(inp, blocks)
        scores = await self._embed_scores(query, [f for f in facts if not is_own(f, inp.entity_id)], attribution, stats)
        retrieval: Retrieval = "embedding" if scores is not None else "lexical"
        if scores is None:
            try:
                indexed = await self.memory_index.lexical_scores(
                    query, [f.id for f in facts if not is_own(f, inp.entity_id)], self.config.retrieval_top_k
                )
                scores = dict(indexed) if indexed else lexical_scores(query, facts)
            except Exception:  # noqa: BLE001 - FTS 不可用时只在已知集合内词法回退
                logger.warning("FTS retrieval unavailable; using lexical fallback", exc_info=True)
                scores = lexical_scores(query, facts)
        ranked = rank_known_facts(facts, inp.entity_id, scores)
        own_ids = frozenset(f.id for f in ranked if is_own(f, inp.entity_id))

        def count(text: str) -> int:
            return self.token_counter.count(text, budget.model_id)

        async def compact(bs: Sequence[MemoryBlock]) -> MemoryBlock:
            return await self._compact_blocks(bs, inp, attribution, stats)

        async def compact_current(es: Sequence[EventView]) -> MemoryBlock:
            return await self._compact_current(es, inp, attribution, stats)

        result = await fill_budget(
            profile_text=inp.profile.as_text(),
            facts=ranked,
            own_fact_ids=own_ids,
            beliefs=beliefs,
            recent=inp.current,
            blocks=blocks,
            budget=budget,
            count=count,
            compact=compact,
            compact_current=compact_current,
            inner_thoughts=tuple(e.text for e in inner_tail(inp.inner, self.config.inner_thoughts_limit)),
        )
        meta = HydrationMeta(
            tokens_total=result.tokens_total,
            tokens_by_block=dict(result.tokens_by_block),
            cache_hits=stats.hits,
            cache_misses=stats.misses,
            llm_calls=stats.calls,
            truncated=result.truncated,
            model_id=budget.model_id,
            retrieval=retrieval,
        )
        ctx = HydratedContext(
            seat_id=seat_id,
            entity_id=inp.entity_id,
            act_id=act_id,
            upto_seq=upto_seq,
            profile_block=inp.profile,
            known_facts=result.known_facts,
            beliefs=result.beliefs,
            memory_segments=result.blocks,
            recent_raw_events=result.recent,
            inner_thoughts=result.inner_thoughts,
            meta=meta,
        )
        if self.config.history_recall_tokens:
            candidates = rank_history_events(query, inp.events, current_act_id=act_id, depth=inp.depth)
            recall = select_history_recall(
                candidates,
                base=ctx,
                token_limit=self.config.history_recall_tokens,
                event_limit=self.config.history_recall_limit,
                context_limit=budget.context_window - budget.reserve_for_output,
                count=count,
            )
            ctx = replace(ctx, history_recall=recall)
            selected = len(recall.excerpts) if recall else 0
            tokens = dict(result.tokens_by_block)
            # 用完整渲染的边际差额计入补充，不把分块 token 估算假装成可加。
            tokens["history_recall"] = count(ctx.as_text()) - result.tokens_total
            truncated = meta.truncated
            if len(candidates.ranked) > selected or (candidates.eligible_count and recall is None):
                truncated = (*truncated, "history_recall_omitted")
            meta = replace(
                meta,
                tokens_total=count(ctx.as_text()),
                tokens_by_block=tokens,
                truncated=truncated,
                history_recall_candidates=candidates.eligible_count,
                history_recall_matches=len(candidates.ranked),
                history_recall_selected=selected,
                history_recall_omitted=candidates.eligible_count - selected,
            )
            ctx = replace(ctx, meta=meta)
        logger.info(
            "hydrated seat=%s act=%s tokens=%d segments=%d facts=%d hits=%d misses=%d calls=%d truncated=%s",
            seat_id,
            act_id,
            meta.tokens_total,
            len(ctx.memory_segments),
            len(ctx.known_facts),
            stats.hits,
            stats.misses,
            stats.calls,
            list(meta.truncated),
        )
        return ctx

    async def estimate(
        self, seat_id: SeatId, act_id: ActId, budget: Budget, attribution: CallContext | None = None
    ) -> HydrationEstimate:
        """零模型调用：只查缓存命中与 token 估算（§4.5）。"""
        logger.info("estimate seat=%s act=%s window=%d", seat_id, act_id, budget.context_window)
        inp = await self._load(seat_id, act_id, None)

        def count(text: str) -> int:
            return self.token_counter.count(text, budget.model_id)

        inner = inner_tail(inp.inner, self.config.inner_thoughts_limit)
        beliefs, belief_ids = self._beliefs(inp)
        blocks: list[MemoryBlock] = []
        pending_tokens = 0
        pd = pm = 0
        for seg in inp.segments:
            dkey = self._distill_key(seg, inp, attribution)
            distilled = await self._cache_get(dkey.to_str())
            mono = await self._cache_get(self._monologue_key(dkey, inp.entity_id, attribution).to_str())
            if distilled is None:
                pd += 1
            if mono is None:
                pm += 1
                pending_tokens += int(count(seg.transcript()) * self.config.draft_estimate_ratio)
            blocks.append(
                MemoryBlock(
                    act_id=seg.act_id,
                    act_depth=inp.depth[seg.act_id],
                    scope_label=SCOPE_LABELS.get(seg.kind, "公开"),
                    sub_channel_id=seg.sub_channel_id,
                    text=mono or "",
                )
            )
        base = HydratedContext(
            seat_id=seat_id,
            entity_id=inp.entity_id,
            act_id=act_id,
            upto_seq=None,
            profile_block=inp.profile,
            known_facts=tuple(f for f in inp.facts if f.id not in belief_ids),
            beliefs=beliefs,
            memory_segments=tuple(blocks),
            recent_raw_events=inp.current,
            inner_thoughts=tuple(e.text for e in inner),
        )
        base_tokens = count(base.as_text())
        est = base_tokens + pending_tokens
        limit = budget.context_window - budget.reserve_for_output
        # 补充不会触发压缩；pending_compacts只根据未放补充的基底估算。
        pc = 1 if est > limit and inp.segments else 0
        if self.config.history_recall_tokens:
            candidates = rank_history_events(
                self._query_text(inp, blocks), inp.events, current_act_id=act_id, depth=inp.depth
            )
            unknown_query = not (self.config.query_recent_events and inp.current) and blocks and not blocks[-1].text
            if unknown_query and candidates.eligible_count:
                # 回退查询依赖尚未生成的独白，只能预留补充上界，不能伪造检索结果。
                est += min(self.config.history_recall_tokens, max(0, limit - est))
            else:
                recall = select_history_recall(
                    candidates,
                    base=base,
                    token_limit=self.config.history_recall_tokens,
                    event_limit=self.config.history_recall_limit,
                    context_limit=limit - pending_tokens,
                    count=count,
                )
                est += count(replace(base, history_recall=recall).as_text()) - base_tokens
        out = HydrationEstimate(est_tokens=est, pending_distills=pd, pending_monologues=pm, pending_compacts=pc)
        logger.info("estimate seat=%s act=%s → %s", seat_id, act_id, out)
        return out

    async def prewarm(self, act_id: ActId, attribution: CallContext | None) -> int:
        """幕定稿后预蒸馏该幕各段并为每个成员做独白；返回本次新增的模型调用数。"""
        if not self.config.prewarm:
            logger.info("prewarm disabled; act=%s skipped", act_id)
            return 0
        _warn_if_write_transaction("prewarm")
        act = await self.acts.get(act_id)
        if act is None:
            raise NotFound("act", act_id)
        calls = 0
        for seat in await self.seats.by_channel(act.channel_id):
            if seat.role != "character" or not seat.entity_id:
                continue
            try:
                inp = await self._load(seat.id, act_id, None)
            except Exception:  # noqa: BLE001 - 预热失败只记日志，不影响定稿
                logger.warning("prewarm load failed seat=%s act=%s", seat.id, act_id, exc_info=True)
                continue
            if not inp.current:
                continue
            stats = _Stats()
            for seg in segmentize(inp.current, inp.lineage):
                try:
                    await self._segment_block(seg, inp, attribution, stats)
                except Exception:  # noqa: BLE001
                    logger.warning("prewarm segment failed act=%s sub=%s", act_id, seg.sub_channel_id, exc_info=True)
            calls += stats.calls
        logger.info("prewarm act=%s model_calls=%d", act_id, calls)
        return calls
