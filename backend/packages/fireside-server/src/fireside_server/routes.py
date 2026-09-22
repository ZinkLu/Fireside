"""API 路由，按业务域分组。"""

from fastapi import APIRouter, HTTPException
from fireside_channel import Channel
from fireside_export.export import ModuleExport, ScriptExport
from fireside_rehearsal.settings import available_models, resolve_model
from fireside_timeline import Branch
from fireside_world import Fact, Layer

from fireside_server.container import Container
from fireside_server.schemas import (
    ActView,
    BranchCreateRequest,
    ChannelBundle,
    ModelsResponse,
    RunActRequest,
    TimelineView,
)


def build_router(c: Container) -> APIRouter:  # noqa: C901
    router = APIRouter(prefix="/api")

    def _channel_or_404(channel_id: str) -> Channel:
        channel = c.channels.get_channel(channel_id)
        if channel is None:
            raise HTTPException(404, "channel 不存在")
        return channel

    def _branch_or_404(branch_id: str) -> Branch:
        branch = c.timeline.get_branch(branch_id)
        if branch is None:
            raise HTTPException(404, "这条平行线不存在")
        return branch

    def _act_view(channel_id: str, act_id: str) -> ActView:
        act = c.acts.get_act(act_id)
        if act is None:
            raise HTTPException(404, "这一幕不存在")
        return ActView(act=act, messages=c.screen.list_by_act(channel_id, act_id))

    # ---- 模型选择 ----

    @router.get("/models")
    def models() -> ModelsResponse:
        return ModelsResponse(default=resolve_model(), models=available_models())

    # ---- channel 域 ----

    @router.get("/channels")
    def list_channels() -> list[ChannelBundle]:
        return [_bundle(ch) for ch in c.channels.list_channels()]

    @router.get("/channels/{channel_id}")
    def get_channel(channel_id: str) -> ChannelBundle:
        return _bundle(_channel_or_404(channel_id))

    def _bundle(channel: Channel) -> ChannelBundle:
        world = c.worlds.get_world(channel.world_id)
        if world is None:
            raise HTTPException(500, "channel 指向的世界不存在")
        canon = c.timeline.canon(channel.id)
        return ChannelBundle(
            world=world,
            channel=channel,
            characters=c.worlds.list_characters(channel.world_id),
            seats=c.channels.list_seats(channel.id),
            branches=c.timeline.list_branches(channel.id),
            canon_branch_id=canon.id if canon else None,
        )

    # ---- timeline 域 ----

    @router.post("/channels/{channel_id}/branches")
    def create_branch(channel_id: str, req: BranchCreateRequest) -> Branch:
        _channel_or_404(channel_id)
        return c.timeline.create_branch(channel_id, req.from_act_id, req.name)

    @router.post("/branches/{branch_id}/canon")
    def set_canon(branch_id: str) -> Branch:
        branch = _branch_or_404(branch_id)
        c.timeline.set_canon(branch_id)
        return branch

    @router.get("/branches/{branch_id}/timeline")
    def branch_timeline(branch_id: str) -> TimelineView:
        branch = _branch_or_404(branch_id)
        chain = c.timeline.lineage(branch.tip_act_id) if branch.tip_act_id else []
        entries = [_act_view(branch.channel_id, act_id) for act_id in chain]
        draft = c.rehearsal.draft_for(branch_id)
        draft_view = _act_view(branch.channel_id, draft.id) if draft else None
        return TimelineView(branch=branch, entries=entries, draft=draft_view)

    # ---- rehearsal 域 ----

    @router.post("/branches/{branch_id}/acts")
    async def run_act(branch_id: str, req: RunActRequest) -> ActView:
        branch = _branch_or_404(branch_id)
        try:
            act = await c.rehearsal.run_act(branch_id, req.direction, model=req.model, rounds=req.rounds)
        except ValueError as e:
            raise HTTPException(409, str(e)) from e
        except Exception as e:  # 模型调用失败（缺 key、网络等）
            raise HTTPException(502, f"模型调用失败：{e}") from e
        return _act_view(branch.channel_id, act.id)

    @router.post("/branches/{branch_id}/acts/{act_id}/commit")
    def commit_act(branch_id: str, act_id: str) -> ActView:
        branch = _branch_or_404(branch_id)
        try:
            act = c.rehearsal.commit_act(branch_id, act_id)
        except (KeyError, ValueError) as e:
            raise HTTPException(409, str(e)) from e
        return _act_view(branch.channel_id, act.id)

    @router.delete("/acts/{act_id}")
    def discard_act(act_id: str) -> dict[str, bool]:
        try:
            c.rehearsal.discard_draft(act_id)
        except ValueError as e:
            raise HTTPException(409, str(e)) from e
        return {"ok": True}

    # ---- world 域（Wikipedia）----

    @router.get("/worlds/{world_id}/facts")
    def list_facts(world_id: str, layer: Layer | None = None) -> list[Fact]:
        return c.wikipedia.list_facts(world_id, layer=layer)

    @router.post("/acts/{act_id}/facts/{fact_id}/accept")
    def accept_fact(act_id: str, fact_id: str) -> Fact:
        act = c.acts.get_act(act_id)
        if act is None or act.summary is None:
            raise HTTPException(404, "这一幕不存在或尚无总结")
        candidate = next((f for f in act.summary.fact_candidates if f.id == fact_id), None)
        if candidate is None:
            raise HTTPException(404, "设定候选不存在")
        conflicts = c.wikipedia.find_conflicts(candidate)
        if conflicts:
            raise HTTPException(409, f"与既有设定重复：{conflicts[0].statement}")
        c.wikipedia.add_fact(candidate)
        return candidate

    @router.post("/facts/{fact_id}/promote")
    def promote_fact(fact_id: str) -> Fact:
        if c.wikipedia.get_fact(fact_id) is None:
            raise HTTPException(404, "设定不存在")
        return c.wikipedia.promote(fact_id)

    # ---- export 域 ----

    @router.get("/exports/module/{world_id}")
    def export_module(world_id: str) -> ModuleExport:
        return c.exporter.export_module(world_id)

    @router.get("/exports/script/{branch_id}")
    def export_script(branch_id: str) -> ScriptExport:
        _branch_or_404(branch_id)
        return c.exporter.export_script(branch_id)

    return router
