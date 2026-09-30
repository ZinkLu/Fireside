"""API 路由，按业务域分组。

错误约定（app.py 的异常处理器）：KeyError → 404，ValueError → 409；
调模型的路由把其余异常（缺 key、网络、模型输出不合法）包成 502。
"""

from collections.abc import Awaitable, Callable
from itertools import cycle

from fastapi import APIRouter, HTTPException, Response
from fireside_channel import PLAYER_PERSONAS, Channel, Mode, Seat
from fireside_diagnosis import Comparison, DiagnosisReport, Reminder
from fireside_export import module_html, module_markdown, script_html, script_markdown
from fireside_export.export import ModuleExport, ScriptExport
from fireside_rehearsal import Act
from fireside_rehearsal.settings import available_models, model_name
from fireside_timeline import Branch
from fireside_world import CharacterProfile, Fact, FactTermination, Layer, Origin, World

from fireside_server.container import Container
from fireside_server.schemas import (
    ActView,
    BranchCreateRequest,
    BranchFactsView,
    BranchUpdateRequest,
    ChannelBundle,
    ChannelCreateRequest,
    CharacterCreateRequest,
    CharacterUpdateRequest,
    CompareRequest,
    FactCreateRequest,
    FactUpdateRequest,
    ModelsResponse,
    NarrationRequest,
    RunActRequest,
    SeatCreateRequest,
    SeatUpdateRequest,
    SegmentRequest,
    TimelineView,
    TurnRequest,
    WorldBundle,
    WorldCreateRequest,
    WorldUpdateRequest,
)

_MEDIA_TYPES = {"md": "text/markdown; charset=utf-8", "html": "text/html; charset=utf-8"}


async def _model_call[T](fn: Callable[[], Awaitable[T]]) -> T:
    try:
        return await fn()
    except (KeyError, ValueError, HTTPException):
        raise
    except Exception as e:  # 模型调用失败（缺 key、网络、输出不合法等）
        raise HTTPException(502, f"模型调用失败：{e}") from e


def build_router(c: Container) -> APIRouter:  # noqa: C901
    router = APIRouter(prefix="/api")

    def _require[T](value: T | None, what: str) -> T:
        if value is None:
            raise HTTPException(404, f"{what}不存在")
        return value

    def _channel(channel_id: str) -> Channel:
        return _require(c.channels.get_channel(channel_id), "这部剧本")

    def _branch(branch_id: str) -> Branch:
        return _require(c.timeline.get_branch(branch_id), "这条平行线")

    def _act(act_id: str) -> Act:
        return _require(c.acts.get_act(act_id), "这一幕")

    def _act_view(act: Act, viewer: str | None = None) -> ActView:
        """作者视图：全部场景 + 总结。角色视图：只有该角色有成员资格的场景，看不见方向与总结（P3）。"""
        channel = _channel(act.channel_id)
        subs = c.channels.list_sub_channels(channel.id, act.id)
        if viewer is None:
            accepted = {f.statement for f in c.wikipedia.list_facts(channel.world_id)}
            summary = act.summary
            terminated = {t.fact_id for t in c.wikipedia.terminations_at(act.id)}
            return ActView(
                act=act,
                messages=c.screen.list_by_act(act.id),
                channels=subs,
                accepted_candidate_ids=[f.id for f in summary.fact_candidates if f.statement in accepted]
                if summary
                else [],
                accepted_termination_ids=[t.id for t in summary.termination_candidates if t.fact_id in terminated]
                if summary
                else [],
                busy=c.rehearsal.is_busy(act.id),
            )
        visible = c.hydrator.visible_channel_ids(viewer, channel)
        hidden = act.model_copy(update={"direction": "", "director_notes": {}, "summary": None})
        return ActView(
            act=hidden,
            messages=c.screen.list_by_act(act.id, visible),
            channels=[s for s in subs if s.id in visible],
            busy=c.rehearsal.is_busy(act.id),
        )

    # ---- 模型选择 ----

    @router.get("/models")
    def models() -> ModelsResponse:
        return ModelsResponse(default=model_name(), models=available_models())

    # ---- world 域：世界 / 角色 ----

    @router.get("/worlds")
    def list_worlds() -> list[World]:
        return c.worlds.list_worlds()

    @router.post("/worlds")
    def create_world(req: WorldCreateRequest) -> World:
        world = World(name=req.name.strip(), description=req.description.strip())
        c.worlds.save_world(world)
        return world

    @router.get("/worlds/{world_id}")
    def get_world(world_id: str) -> WorldBundle:
        world = _require(c.worlds.get_world(world_id), "世界")
        return WorldBundle(
            world=world,
            characters=c.worlds.list_characters(world_id),
            channels=c.channels.list_channels(world_id),
        )

    @router.patch("/worlds/{world_id}")
    def update_world(world_id: str, req: WorldUpdateRequest) -> World:
        world = _require(c.worlds.get_world(world_id), "世界")
        world = world.model_copy(update=req.model_dump(exclude_none=True))
        c.worlds.save_world(world)
        return world

    @router.post("/worlds/{world_id}/characters")
    def create_character(world_id: str, req: CharacterCreateRequest) -> CharacterProfile:
        _require(c.worlds.get_world(world_id), "世界")
        profile = CharacterProfile(world_id=world_id, name=req.name.strip(), persona=req.persona.strip())
        c.worlds.save_character(profile)
        return profile

    @router.patch("/characters/{character_id}")
    def update_character(character_id: str, req: CharacterUpdateRequest) -> CharacterProfile:
        profile = _require(c.worlds.get_character(character_id), "角色")
        profile = profile.model_copy(update=req.model_dump(exclude_none=True))
        c.worlds.save_character(profile)
        return profile

    @router.delete("/characters/{character_id}")
    def delete_character(character_id: str) -> dict[str, bool]:
        profile = _require(c.worlds.get_character(character_id), "角色")
        for channel in c.channels.list_channels(profile.world_id):
            if any(s.character_id == character_id for s in c.channels.list_seats(channel.id)):
                raise ValueError(f"这个角色在「{channel.name}」里有席位，先让他离席")
        c.worlds.delete_character(character_id)
        return {"ok": True}

    # ---- world 域：设定（Wikipedia）----

    @router.get("/worlds/{world_id}/facts")
    def list_facts(world_id: str, layer: Layer | None = None) -> list[Fact]:
        return c.wikipedia.list_facts(world_id, layer=layer)

    @router.post("/worlds/{world_id}/facts")
    def create_fact(world_id: str, req: FactCreateRequest) -> Fact:
        """驱动席在幕外直接写下的设定：出处 = 驱动席，归属层由此定为世界层（闸二）。"""
        _require(c.worlds.get_world(world_id), "世界")
        fact = Fact(statement=req.statement.strip(), world_id=world_id, origin=Origin.DRIVER, secret=req.secret)
        duplicates = c.wikipedia.find_conflicts(fact)
        if duplicates:
            raise ValueError(f"与既有设定重复：{duplicates[0].statement}")
        c.wikipedia.add_fact(fact)
        return fact

    @router.patch("/facts/{fact_id}")
    def update_fact(fact_id: str, req: FactUpdateRequest) -> Fact:
        _require(c.wikipedia.get_fact(fact_id), "设定")
        statement = req.statement.strip() if req.statement is not None else None
        return c.wikipedia.revise(fact_id, statement=statement or None, secret=req.secret)

    @router.delete("/facts/{fact_id}")
    def delete_fact(fact_id: str) -> dict[str, bool]:
        _require(c.wikipedia.get_fact(fact_id), "设定")
        c.wikipedia.remove(fact_id)
        return {"ok": True}

    @router.post("/facts/{fact_id}/promote")
    def promote_fact(fact_id: str) -> Fact:
        _require(c.wikipedia.get_fact(fact_id), "设定")
        return c.wikipedia.promote(fact_id)

    # ---- channel 域：剧本 / 席位 ----

    def _bundle(channel: Channel) -> ChannelBundle:
        world = _require(c.worlds.get_world(channel.world_id), "世界")
        canon = c.timeline.canon(channel.id)
        return ChannelBundle(
            world=world,
            channel=channel,
            characters=c.worlds.list_characters(channel.world_id),
            seats=c.channels.list_seats(channel.id),
            branches=c.timeline.list_branches(channel.id),
            canon_branch_id=canon.id if canon else None,
            player_personas=PLAYER_PERSONAS,
        )

    @router.get("/channels")
    def list_channels() -> list[ChannelBundle]:
        return [_bundle(ch) for ch in c.channels.list_channels()]

    @router.get("/channels/{channel_id}")
    def get_channel(channel_id: str) -> ChannelBundle:
        return _bundle(_channel(channel_id))

    @router.post("/worlds/{world_id}/channels")
    def create_channel(world_id: str, req: ChannelCreateRequest) -> ChannelBundle:
        _require(c.worlds.get_world(world_id), "世界")
        characters = {ch.id for ch in c.worlds.list_characters(world_id)}
        cast = [cid for cid in dict.fromkeys(req.character_ids) if cid in characters]
        channel = Channel(world_id=world_id, name=req.name.strip(), mode=req.mode, member_character_ids=cast)
        c.channels.save_channel(channel)
        personas = cycle(PLAYER_PERSONAS)
        for cid in cast:
            persona = next(personas) if req.mode is Mode.TRPG else None
            c.channels.save_seat(Seat(channel_id=channel.id, character_id=cid, player_persona=persona))
        c.timeline.create_branch(
            channel.id, from_act_id=None, name="主线" if req.mode is Mode.SCREENWRITER else "第一桌"
        )
        return _bundle(channel)

    @router.post("/channels/{channel_id}/seats")
    def add_seat(channel_id: str, req: SeatCreateRequest) -> Seat:
        channel = _channel(channel_id)
        profile = _require(c.worlds.get_character(req.character_id), "角色")
        if profile.world_id != channel.world_id:
            raise ValueError("角色不属于这个世界")
        if any(s.character_id == profile.id for s in c.channels.list_seats(channel_id)):
            raise ValueError("这个角色已经在席")
        persona = next(iter(PLAYER_PERSONAS)) if channel.mode is Mode.TRPG else None
        seat = Seat(channel_id=channel_id, character_id=profile.id, player_persona=persona)
        c.channels.save_seat(seat)
        c.channels.save_channel(
            channel.model_copy(update={"member_character_ids": [*channel.member_character_ids, profile.id]})
        )
        return seat

    @router.patch("/seats/{seat_id}")
    def update_seat(seat_id: str, req: SeatUpdateRequest) -> Seat:
        """换人要便宜（P3）：席位的占据者随时可在人与 Agent 之间切换。"""
        seat = _require(c.channels.get_seat(seat_id), "席位")
        if req.player_persona is not None and req.player_persona not in PLAYER_PERSONAS:
            raise ValueError("没有这种玩家人格")
        seat = seat.model_copy(update=req.model_dump(exclude_none=True))
        c.channels.save_seat(seat)
        return seat

    @router.delete("/seats/{seat_id}")
    def delete_seat(seat_id: str) -> dict[str, bool]:
        seat = _require(c.channels.get_seat(seat_id), "席位")
        for branch in c.timeline.list_branches(seat.channel_id):
            draft = c.rehearsal.draft_for(branch.id)
            if draft and draft.in_progress:
                raise ValueError("有一幕正在推演，推完再让角色离席")
        c.channels.delete_seat(seat_id)
        channel = _channel(seat.channel_id)
        members = [m for m in channel.member_character_ids if m != seat.character_id]
        c.channels.save_channel(channel.model_copy(update={"member_character_ids": members}))
        return {"ok": True}

    # ---- timeline 域 ----

    @router.post("/channels/{channel_id}/branches")
    def create_branch(channel_id: str, req: BranchCreateRequest) -> Branch:
        _channel(channel_id)
        if req.from_act_id is not None and not _act(req.from_act_id).committed:
            raise ValueError("只能从已定稿的幕开平行线")
        return c.timeline.create_branch(channel_id, req.from_act_id, req.name)

    @router.patch("/branches/{branch_id}")
    def rename_branch(branch_id: str, req: BranchUpdateRequest) -> Branch:
        _branch(branch_id)
        return c.timeline.rename_branch(branch_id, req.name.strip())

    @router.post("/branches/{branch_id}/canon")
    def set_canon(branch_id: str) -> Branch:
        branch = _branch(branch_id)
        c.timeline.set_canon(branch_id)
        return branch

    @router.get("/branches/{branch_id}/timeline")
    def branch_timeline(branch_id: str, viewer: str | None = None) -> TimelineView:
        """viewer = 角色 id 时是角色视图：只投影该角色看得见的（与 Agent 实例拿到的 context 同源）。"""
        branch = _branch(branch_id)
        chain = c.timeline.lineage(branch.tip_act_id) if branch.tip_act_id else []
        entries = [_act_view(_act(act_id), viewer) for act_id in chain]
        draft = c.rehearsal.draft_for(branch_id)
        draft_view = _act_view(draft, viewer) if draft else None
        return TimelineView(branch=branch, entries=entries, draft=draft_view, viewer=viewer)

    @router.get("/branches/{branch_id}/facts")
    def branch_facts(branch_id: str) -> BranchFactsView:
        branch = _branch(branch_id)
        channel = _channel(branch.channel_id)
        draft = c.rehearsal.draft_for(branch_id)
        draft_id = draft.id if draft else None
        effective = c.wikipedia.effective_facts(channel.world_id, branch.tip_act_id, draft_act_id=draft_id)
        chain = set(c.timeline.lineage(branch.tip_act_id)) if branch.tip_act_id else set()
        if draft_id:
            chain.add(draft_id)
        all_facts = c.wikipedia.list_facts(channel.world_id)
        on_line = [
            f for f in all_facts if f.layer is Layer.WORLD or (f.channel_id == channel.id and f.born_act_id in chain)
        ]
        effective_ids = {f.id for f in effective}
        # 可带过来的：出生在别的线已定稿幕上、且本线还没有同文设定（带过来的是副本，原件仍在原线）
        known = {f.statement for f in on_line}
        elsewhere = [
            f
            for f in all_facts
            if f.layer is Layer.CHANNEL
            and f.channel_id == channel.id
            and f.statement not in known
            and f.born_act_id is not None
            and (act := c.acts.get_act(f.born_act_id)) is not None
            and act.committed
        ]
        return BranchFactsView(
            effective=effective,
            elsewhere=elsewhere,
            terminated=[f for f in on_line if f.id not in effective_ids],
        )

    @router.post("/branches/{branch_id}/facts/{fact_id}/cherry-pick")
    def cherry_pick_fact(branch_id: str, fact_id: str) -> Fact:
        _branch(branch_id)
        _require(c.wikipedia.get_fact(fact_id), "设定")
        return c.timeline.cherry_pick_fact(fact_id, branch_id)

    # ---- rehearsal 域 ----

    @router.post("/branches/{branch_id}/acts")
    async def run_act(branch_id: str, req: RunActRequest) -> ActView:
        _branch(branch_id)
        act = await _model_call(
            lambda: c.rehearsal.run_act(
                branch_id,
                req.direction.strip(),
                model=req.model,
                rounds=req.rounds,
                narrate=req.narrate,
                director_notes=req.director_notes,
                auto_direct=req.auto_direct,
            )
        )
        return _act_view(act)

    @router.post("/acts/{act_id}/segments")
    async def add_segment(act_id: str, req: SegmentRequest) -> ActView:
        _act(act_id)
        if req.kind == "private":
            act = await _model_call(
                lambda: c.rehearsal.add_private_segment(
                    act_id,
                    req.member_ids,
                    rounds=req.rounds,
                    location=req.location,
                    setup=req.setup,
                    model=req.model,
                )
            )
        else:
            act = await _model_call(
                lambda: c.rehearsal.add_public_segment(
                    act_id, rounds=req.rounds, narration=req.narration, narrate=req.narrate, model=req.model
                )
            )
        return _act_view(act)

    @router.post("/acts/{act_id}/narration")
    def add_narration(act_id: str, req: NarrationRequest) -> ActView:
        _act(act_id)
        return _act_view(c.rehearsal.add_narration(act_id, req.content))

    @router.post("/acts/{act_id}/turn")
    async def submit_turn(act_id: str, req: TurnRequest) -> ActView:
        _act(act_id)
        act = await _model_call(
            lambda: c.rehearsal.submit_turn(
                act_id,
                req.character_id,
                action=req.action,
                dialogue=req.dialogue,
                attempt=req.attempt,
                ooc=req.ooc,
            )
        )
        return _act_view(act)

    @router.post("/branches/{branch_id}/acts/{act_id}/commit")
    def commit_act(branch_id: str, act_id: str) -> ActView:
        _branch(branch_id)
        return _act_view(c.rehearsal.commit_act(branch_id, act_id))

    @router.delete("/acts/{act_id}")
    def discard_act(act_id: str) -> dict[str, bool]:
        c.rehearsal.discard_draft(act_id)
        return {"ok": True}

    @router.post("/acts/{act_id}/candidates/{candidate_id}/accept")
    def accept_candidate(act_id: str, candidate_id: str) -> Fact:
        return c.rehearsal.accept_candidate(act_id, candidate_id)

    @router.post("/acts/{act_id}/terminations/{termination_id}/accept")
    def accept_termination(act_id: str, termination_id: str) -> FactTermination:
        return c.rehearsal.accept_termination(act_id, termination_id)

    @router.post("/acts/{act_id}/dismiss/{item_id}")
    def dismiss(act_id: str, item_id: str) -> ActView:
        return _act_view(c.rehearsal.dismiss(act_id, item_id))

    # ---- diagnosis 域 ----

    @router.get("/branches/{branch_id}/diagnosis")
    def diagnosis(branch_id: str) -> DiagnosisReport:
        _branch(branch_id)
        return c.diagnosis.report(branch_id)

    @router.get("/branches/{branch_id}/reminders")
    def reminders(branch_id: str, members: str = "") -> list[Reminder]:
        _branch(branch_id)
        member_ids = [m for m in members.split(",") if m] or None
        return c.diagnosis.reminders(branch_id, member_ids)

    @router.post("/branches/{branch_id}/compare")
    async def compare(branch_id: str, req: CompareRequest) -> Comparison:
        _branch(branch_id)
        _branch(req.other_branch_id)
        return await _model_call(lambda: c.diagnosis.compare(branch_id, req.other_branch_id, model=req.model))

    # ---- export 域 ----

    @router.get("/exports/module/{world_id}", response_model=None)
    def export_module(world_id: str, format: str = "json") -> ModuleExport | Response:
        _require(c.worlds.get_world(world_id), "世界")
        module = c.exporter.export_module(world_id)
        if format == "md":
            return Response(module_markdown(module), media_type=_MEDIA_TYPES["md"])
        if format == "html":
            return Response(module_html(module), media_type=_MEDIA_TYPES["html"])
        return module

    @router.get("/exports/script/{branch_id}", response_model=None)
    def export_script(branch_id: str, format: str = "json") -> ScriptExport | Response:
        _branch(branch_id)
        script = c.exporter.export_script(branch_id)
        if format == "md":
            return Response(script_markdown(script), media_type=_MEDIA_TYPES["md"])
        if format == "html":
            return Response(script_html(script), media_type=_MEDIA_TYPES["html"])
        return script

    return router
