"""幕与推演、子 channel、开辟申请（30-contracts/01-rest-api.md §6 / §7）。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from fireside_channel.domain.model import Author, Content
from fireside_kernel.errors import NotFound, ValidationError, VisibilityDenied
from fireside_kernel.ids import ActId, BranchId, RunId, SeatId, SubChannelId
from fireside_rehearsal.application.acts import DirectionInput
from fireside_rehearsal.domain.model import ActPlan, Placeholder
from fireside_store.codec import from_jsonable
from fireside_timeline.domain.model import Scene
from pydantic import BaseModel, Field

from fireside_server.adapters import precompute_degraded_summaries
from fireside_server.container import Container
from fireside_server.deps import (
    View,
    act_quote_service,
    act_service,
    adjudication_service,
    advance_service,
    author_view,
    channel_event_service,
    channel_of_act,
    channel_query_service,
    composition_service,
    ensure_view_channel,
    get_container,
    read,
    repo_cast_provider,
    repo_entity_probe,
    run_service,
    suggest_service,
    view_dep,
    write,
)
from fireside_server.dto import act_detail_dto, event_dto, j, run_dto

if TYPE_CHECKING:
    from fireside_adjudication.application import AdjudicationService
    from fireside_channel.application import ChannelEventService, ChannelQueryService
    from fireside_rehearsal.application import (
        ActQuoteService,
        ActService,
        AdvanceService,
        RepoCastProvider,
        RepoEntityProbe,
        RunService,
        SuggestService,
    )
    from fireside_rehearsal.domain.model import Run

    from fireside_server.composition import CompositionService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["acts"])
sub_router = APIRouter(tags=["subchannels"])


class PlaceholderIn(BaseModel):
    function: str
    target: str | None = None


class DirectionIn(BaseModel):
    text: str
    granularity: Literal["intent", "scene"] = "intent"
    placeholders: list[PlaceholderIn] = Field(default_factory=list)
    axis: Literal["information", "agency", "life", "outcome", "cost", "none"] | None = None

    def to_input(self) -> DirectionInput:
        return DirectionInput(
            text=self.text,
            granularity=self.granularity,
            axis=self.axis,
            placeholders=tuple(Placeholder(function=p.function, target=p.target) for p in self.placeholders),
        )


class SceneIn(BaseModel):
    time: str | None = None
    place: str | None = None
    setting: str | None = None


class OpenActIn(BaseModel):
    direction: DirectionIn
    present_seat_ids: list[SeatId]
    title: str | None = None
    scene: SceneIn | None = None
    is_key_act: bool = False


class ActPatch(BaseModel):
    direction: DirectionIn | None = None
    present_seat_ids: list[SeatId] | None = None
    title: str | None = None
    scene: SceneIn | None = None
    is_key_act: bool | None = None


class PlanIn(BaseModel):
    plan: dict[str, Any] | None = None


class HumanTurnIn(BaseModel):
    seat_id: SeatId
    speech: str | None = None
    action: str | None = None


class SkipIn(BaseModel):
    seat_id: SeatId
    mode: Literal["skip", "let_agent"] = "skip"


class TextIn(BaseModel):
    text: str


class SuggestIn(BaseModel):
    axis: str


class AdvanceIn(BaseModel):
    acts: int = 1
    budget_usd_micros: int | None = None
    auto_commit: bool = True
    dry_run: bool = False


class SubChannelIn(BaseModel):
    kind: Literal["private", "director", "adjudication", "ooc"]
    member_seat_ids: list[SeatId] = Field(default_factory=list)
    cue_level: Literal["none", "observable_cue"] | None = None
    place_hint: str | None = None


class ManualResultIn(BaseModel):
    actor_seat_id: SeatId
    intent: str
    success: bool


class MessageIn(BaseModel):
    text: str
    kind: str | None = None
    seat_id: SeatId | None = None
    result: ManualResultIn | None = None


class CloseIn(BaseModel):
    action_phrase: str | None = None
    cue: str | None = None


class RunRoundsIn(BaseModel):
    rounds: int = 1


class RequestIn(BaseModel):
    kind: Literal["private", "ooc"] = "private"
    with_seat_ids: list[SeatId]
    seat_id: SeatId | None = None


def _scene(s: SceneIn | None) -> Scene | None:
    return Scene(time=s.time, place=s.place, setting=s.setting) if s else None


def _plan(body: PlanIn | None) -> ActPlan | None:
    return from_jsonable(ActPlan, body.plan) if body and body.plan else None


async def _detail(
    c: Container,
    acts: ActService,
    quotes: ActQuoteService,
    act_id: ActId,
    view: View,
    *,
    with_quote: bool = False,
) -> dict[str, Any]:
    async with read(c) as u:
        ch_id = await channel_of_act(u, act_id)
        if not view.is_author and view.channel_id != ch_id:
            raise VisibilityDenied("这部剧本不在你的视角里")
        detail = await acts.act_detail(act_id)
        q = None
        if with_quote and view.is_author and detail.act.status == "draft":
            try:
                q = await quotes.quote_act(act_id)
            except Exception:  # noqa: BLE001 - 报价失败不影响详情
                logger.debug("quote for detail failed", exc_info=True)
    return act_detail_dto(detail, is_author=view.is_author, quote=q)


_AUTHOR = View(principal_id=None, is_guest=False, is_author=True)


async def _submit_run(c: Container, run: Run, kind: str = "run") -> str:
    executor, coordinator = await c.run_executor(), await c.coordinator()
    h = c.runner.submit(
        kind,
        lambda: executor.execute(run.id),
        lock_key=f"branch:{run.branch_id}",
        ref_type="run",
        ref_id=run.id,
        cancel=lambda: coordinator.cancel(run.id),  # 协作式取消是同步回调
    )
    return h.task_id


# ------------------------------------------------------------------ 幕
@router.post("/branches/{branch_id}/acts", status_code=201, operation_id="acts_create")
async def open_act(
    branch_id: BranchId,
    body: OpenActIn,
    force: bool = False,
    c: Container = Depends(get_container),
    composition: CompositionService = Depends(composition_service),
    acts: ActService = Depends(act_service),
    quotes: ActQuoteService = Depends(act_quote_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        act, _rec, _rem = await composition.open_act_with_reminders(
            branch_id=branch_id,
            direction=body.direction.to_input(),
            present_seat_ids=body.present_seat_ids,
            title=body.title,
            scene=_scene(body.scene),
            is_key_act=body.is_key_act,
            force=force,
            parallel_default=c.config.policy.parallel_limit,
        )
    return await _detail(c, acts, quotes, act.id, _AUTHOR, with_quote=True)


@router.get("/acts/{act_id}", operation_id="acts_get")
async def get_act(
    act_id: ActId,
    c: Container = Depends(get_container),
    acts: ActService = Depends(act_service),
    quotes: ActQuoteService = Depends(act_quote_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    return await _detail(c, acts, quotes, act_id, view)


@router.patch("/acts/{act_id}", operation_id="acts_update")
async def patch_act(
    act_id: ActId,
    body: ActPatch,
    c: Container = Depends(get_container),
    acts: ActService = Depends(act_service),
    quotes: ActQuoteService = Depends(act_quote_service),
    composition: CompositionService = Depends(composition_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        await acts.update_draft(
            act_id,
            direction=body.direction.to_input() if body.direction else None,
            present_seat_ids=body.present_seat_ids,
            title=body.title,
            scene=_scene(body.scene),
            is_key_act=body.is_key_act,
        )
        if body.direction is not None or body.present_seat_ids is not None:
            await composition.pre_act_reminders_safe(act_id)
    return await _detail(c, acts, quotes, act_id, _AUTHOR, with_quote=True)


@router.delete("/acts/{act_id}", status_code=204, operation_id="acts_delete")
async def discard_act(
    act_id: ActId,
    c: Container = Depends(get_container),
    acts: ActService = Depends(act_service),
    _: View = Depends(author_view),
) -> Response:
    async with write(c):
        await acts.discard_draft(act_id)
    return Response(status_code=204)


@router.post("/acts/{act_id}/quote", operation_id="acts_quote")
async def quote(
    act_id: ActId,
    body: PlanIn | None = None,
    c: Container = Depends(get_container),
    quotes: ActQuoteService = Depends(act_quote_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c):
        return j(await quotes.quote_act(act_id, plan=_plan(body)))


@router.post("/acts/{act_id}/runs", status_code=202, operation_id="acts_run")
async def start_run(
    act_id: ActId,
    body: PlanIn | None = None,
    c: Container = Depends(get_container),
    runs: RunService = Depends(run_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        run = await runs.start_run(act_id, plan=_plan(body), max_rounds=c.config.rehearsal.max_rounds)
    await _submit_run(c, run)
    return run_dto(run)


@router.post("/acts/{act_id}/summary", status_code=202, operation_id="acts_summarize")
async def regenerate_summary(
    act_id: ActId,
    c: Container = Depends(get_container),
    runs: RunService = Depends(run_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        run = await runs.start_run(act_id, summary_only=True)
    return {"task_id": await _submit_run(c, run, "summary"), "run_id": run.id}


@router.post("/acts/{act_id}/narration", status_code=201, operation_id="acts_narrate")
async def narrate(
    act_id: ActId,
    body: TextIn,
    c: Container = Depends(get_container),
    acts: ActService = Depends(act_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        e = await acts.narrate(act_id, body.text)
    return event_dto(e)


@router.post("/acts/{act_id}/redo", operation_id="acts_redo")
async def redo(
    act_id: ActId,
    c: Container = Depends(get_container),
    acts: ActService = Depends(act_service),
    quotes: ActQuoteService = Depends(act_quote_service),
    view: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        await acts.redo(act_id)
    return await _detail(c, acts, quotes, act_id, view)


@router.post("/acts/{act_id}/commit", operation_id="acts_commit")
async def commit(
    act_id: ActId,
    c: Container = Depends(get_container),
    acts: ActService = Depends(act_service),
    quotes: ActQuoteService = Depends(act_quote_service),
    view: View = Depends(author_view),
) -> dict[str, Any]:
    phrases, cues = c.config.channel.action_phrases, c.config.channel.cue_words
    async with read(c) as u:
        pre = await precompute_degraded_summaries(
            u.sub_channels, u.events, u.channels, c.action_classifier, act_id, phrases=phrases, cues=cues
        )
    async with write(c):
        await acts.commit_act(act_id, classifier=pre, phrases=phrases, cues=cues)
    c.after_commit(act_id)
    return await _detail(c, acts, quotes, act_id, view)


@router.post("/acts/{act_id}/directions/suggest", operation_id="acts_suggest")
async def suggest(
    act_id: ActId,
    body: SuggestIn,
    c: Container = Depends(get_container),
    suggestions: SuggestService = Depends(suggest_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c):
        values, digest, ctx = await suggestions.gather(act_id, body.axis)
    return {
        "axis": body.axis,
        "suggestions": await suggestions.suggest_directions(body.axis, values, digest, ctx),
    }


@router.post("/branches/{branch_id}/advance", operation_id="acts_advance")
async def advance(
    branch_id: BranchId,
    body: AdvanceIn,
    c: Container = Depends(get_container),
    advances: AdvanceService = Depends(advance_service),
    _: View = Depends(author_view),
) -> Any:  # noqa: ANN401 - dry_run 返回报价 JSON，否则 202 JSONResponse；FastAPI 不接受 dict | Response 联合
    if body.dry_run:
        async with read(c):
            return j(await advances.quote_advance(branch_id, body.acts))
    async with write(c):
        task = await advances.create_advance(
            branch_id, acts=body.acts, budget_usd_micros=body.budget_usd_micros, auto_commit=body.auto_commit
        )

    executor, coordinator = await c.advance_executor(), await c.coordinator()
    c.runner.submit(
        "advance",
        lambda: executor.execute(task.id),
        lock_key=f"branch:{branch_id}",
        ref_type="advance",
        ref_id=task.id,
        task_id=task.id,
        cancel=lambda: coordinator.cancel_advance(task.id),
    )
    return JSONResponse({"task_id": task.id, **j(task)}, status_code=202)


# ------------------------------------------------------------------ run
@router.get("/runs/{run_id}", operation_id="acts_run_get")
async def get_run(
    run_id: RunId,
    c: Container = Depends(get_container),
    runs: RunService = Depends(run_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    async with read(c):
        r = await runs.get_run(run_id)
    return run_dto(r, is_author=view.is_author)


@router.post("/runs/{run_id}/cancel", operation_id="acts_cancel")
async def cancel_run(
    run_id: RunId,
    c: Container = Depends(get_container),
    runs: RunService = Depends(run_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        r = await runs.request_cancel(run_id)
    return run_dto(r)


@router.post("/runs/{run_id}/human-turn", operation_id="acts_human_turn")
async def human_turn(
    run_id: RunId,
    body: HumanTurnIn,
    c: Container = Depends(get_container),
    runs: RunService = Depends(run_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    if not view.is_author and view.seat_id != body.seat_id:
        raise VisibilityDenied("只能替自己的席位出手")
    async with write(c):
        r = await runs.human_turn(run_id, body.seat_id, speech=body.speech, action=body.action)
    (await c.coordinator()).signal(run_id, "human_done", body.seat_id)
    return run_dto(r, is_author=view.is_author)


@router.post("/runs/{run_id}/skip-turn", operation_id="acts_skip_turn")
async def skip_turn(
    run_id: RunId,
    body: SkipIn,
    c: Container = Depends(get_container),
    runs: RunService = Depends(run_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    if not view.is_author and view.seat_id != body.seat_id:
        raise VisibilityDenied("只能替自己的席位跳过")
    async with write(c):
        r = await runs.skip_turn(run_id, body.seat_id, body.mode)
    (await c.coordinator()).signal(run_id, body.mode, body.seat_id)
    return run_dto(r, is_author=view.is_author)


# ------------------------------------------------------------------ 子 channel
@router.get("/acts/{act_id}/sub-channels", operation_id="subchannels_list")
async def list_sub_channels(
    act_id: ActId,
    c: Container = Depends(get_container),
    view: View = Depends(view_dep),
) -> list[dict[str, Any]]:
    async with read(c) as u:
        ensure_view_channel(view, await channel_of_act(u, act_id))
        items = await u.sub_channels.by_act(act_id)
        can_speak = view.is_author
        if not view.is_author:
            items = [item for item in items if view.seat_id in item.member_seat_ids]
            seat = await u.seats.get(view.seat_id) if view.seat_id else None
            can_speak = seat is not None and seat.occupant.kind == "human"
        return [
            {
                **j(item),
                "can_message": item.status == "open"
                and can_speak
                and (view.is_author or item.kind in ("private", "ooc")),
            }
            for item in items
        ]


@router.post("/acts/{act_id}/sub-channels", status_code=201, operation_id="subchannels_create")
async def open_sub(
    act_id: ActId,
    body: SubChannelIn,
    c: Container = Depends(get_container),
    events: ChannelEventService = Depends(channel_event_service),
    queries: ChannelQueryService = Depends(channel_query_service),
    cast: RepoCastProvider = Depends(repo_cast_provider),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c) as u:
        ch_id = await channel_of_act(u, act_id)
        requested = body.kind == "private" and bool(await queries.requests(act_id))
        s = await events.open_sub_channel(
            cast,
            channel_id=ch_id,
            act_id=act_id,
            kind=body.kind,
            member_seat_ids=body.member_seat_ids,
            cue_level=body.cue_level,
            place_hint=body.place_hint,
            opened_by="agent_request" if requested else "driver",
        )
    return j(s)


@sub_router.get("/sub-channels/{sub_id}", operation_id="subchannels_get")
async def get_sub(
    sub_id: SubChannelId,
    c: Container = Depends(get_container),
    queries: ChannelQueryService = Depends(channel_query_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    async with read(c):
        d = await queries.sub_channel_detail(sub_id, as_seat=None if view.is_author else view.seat_id)
    return {**j(d.sub_channel), "events": [event_dto(e) for e in d.events]}


@sub_router.post("/sub-channels/{sub_id}/messages", status_code=201, operation_id="subchannels_message")
async def post_message(
    sub_id: SubChannelId,
    body: MessageIn,
    c: Container = Depends(get_container),
    events: ChannelEventService = Depends(channel_event_service),
    adjudication: AdjudicationService = Depends(adjudication_service),
    cast: RepoCastProvider = Depends(repo_cast_provider),
    probe: RepoEntityProbe = Depends(repo_entity_probe),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    async with write(c) as u:
        s = await u.sub_channels.get(sub_id)
        if s is None:
            raise NotFound("sub_channel", sub_id)
        if view.is_author and body.seat_id is None:
            if body.result is not None:
                channel = await u.channels.get(s.channel_id)
                if channel is None:
                    raise NotFound("channel", s.channel_id)
                settings = channel.settings
                res = await adjudication.manual_adjudicate(
                    cast,
                    probe,
                    channel_id=s.channel_id,
                    act_id=s.act_id,
                    actor_seat_id=body.result.actor_seat_id,
                    intent=body.result.intent,
                    success=body.result.success,
                    note=body.text,
                    reveal=settings.adjudication.reveal,
                )
                process_event = await u.events.get(res.process_event_id)
                result_event = await u.events.get(res.result_event_id)
                if process_event is None or result_event is None:
                    raise NotFound("event", res.process_event_id if process_event is None else res.result_event_id)
                return {"process_event": event_dto(process_event), "result_event": event_dto(result_event)}
            kind = body.kind or {"director": "direction_note", "adjudication": "adjudication_process"}.get(
                s.kind, "narration"
            )
            e = await events.append_event(
                cast,
                channel_id=s.channel_id,
                act_id=s.act_id,
                kind=kind,
                author=Author.driver(),
                content=Content(text=body.text),
                sub_channel_id=sub_id,
            )
            return event_dto(e)
        seat_id = view.seat_id if not view.is_author else body.seat_id
        if seat_id is None or seat_id not in s.member_seat_ids:
            raise VisibilityDenied("你不在这段私下场次里")
        seat = await u.seats.get(seat_id)
        if seat is None or seat.occupant.kind != "human":
            raise ValidationError("只有真人占据的席位可以在这里发言")
        kind = "ooc" if s.kind == "ooc" else (body.kind if body.kind in ("speech", "action") else "speech")
        e = await events.append_event(
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind=kind,
            author=Author.seat(seat_id),
            content=Content(text=body.text),
            sub_channel_id=sub_id,
        )
    return event_dto(e)


@sub_router.post("/sub-channels/{sub_id}/close", operation_id="subchannels_close")
async def close_sub(
    sub_id: SubChannelId,
    body: CloseIn,
    c: Container = Depends(get_container),
    events: ChannelEventService = Depends(channel_event_service),
    cast: RepoCastProvider = Depends(repo_cast_provider),
    probe: RepoEntityProbe = Depends(repo_entity_probe),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    phrases, cues = c.config.channel.action_phrases, c.config.channel.cue_words
    pre = None
    if body.action_phrase not in phrases:
        async with read(c) as u:
            pre = await precompute_degraded_summaries(
                u.sub_channels, u.events, u.channels, c.action_classifier, sub_id=sub_id, phrases=phrases, cues=cues
            )
    async with write(c):
        s, summ = await events.close_sub_channel(
            cast,
            probe,
            sub_id,
            action_phrase=body.action_phrase,
            cue=body.cue,
            classifier=pre,
            phrases=phrases,
            cues=cues,
        )
    return {"sub_channel": j(s), "summary_event": event_dto(summ) if summ else None}


@sub_router.post("/sub-channels/{sub_id}/run", status_code=202, operation_id="subchannels_run")
async def run_sub(
    sub_id: SubChannelId,
    body: RunRoundsIn,
    c: Container = Depends(get_container),
    runs: RunService = Depends(run_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c) as u:
        s = await u.sub_channels.get(sub_id)
        if s is None:
            raise NotFound("sub_channel", sub_id)
        run = await runs.start_run(s.act_id, sub_channel_id=sub_id, rounds=body.rounds)
    await _submit_run(c, run)
    return run_dto(run)


@router.get("/acts/{act_id}/requests", operation_id="subchannels_requests")
async def list_requests(
    act_id: ActId,
    c: Container = Depends(get_container),
    queries: ChannelQueryService = Depends(channel_query_service),
    _: View = Depends(author_view),
) -> list[dict[str, Any]]:
    async with read(c):
        return [event_dto(e) for e in await queries.requests(act_id)]


@router.post("/acts/{act_id}/requests", status_code=201, operation_id="subchannels_request_create")
async def create_request(
    act_id: ActId,
    body: RequestIn,
    c: Container = Depends(get_container),
    events: ChannelEventService = Depends(channel_event_service),
    cast: RepoCastProvider = Depends(repo_cast_provider),
    probe: RepoEntityProbe = Depends(repo_entity_probe),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    seat_id = view.seat_id if not view.is_author else body.seat_id
    if not seat_id:
        raise ValidationError("需要以某个席位的身份申请")
    async with write(c) as u:
        ch_id = await channel_of_act(u, act_id)
        e = await events.request_sub_channel(
            cast,
            probe,
            channel_id=ch_id,
            act_id=act_id,
            requester_seat_id=seat_id,
            kind=body.kind,
            with_seat_ids=body.with_seat_ids,
        )
    return event_dto(e)
