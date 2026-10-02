"""幕与推演、子 channel、开辟申请（30-contracts/01-rest-api.md §6 / §7）。"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from fireside_channel.application import events as ch_events
from fireside_channel.application import queries as cq
from fireside_channel.domain.model import Author, Content
from fireside_kernel.errors import NotFound, ValidationError, VisibilityDenied
from fireside_rehearsal.application import acts as acts_uc
from fireside_rehearsal.application import advance as adv_uc
from fireside_rehearsal.application import runs as runs_uc
from fireside_rehearsal.application import suggest as sug_uc
from fireside_rehearsal.application.cast import RepoCastProvider, RepoEntityProbe
from fireside_rehearsal.application.quote import quote_act
from fireside_rehearsal.domain.model import ActPlan, Placeholder
from fireside_store.codec import from_jsonable
from fireside_timeline.domain.model import Scene
from pydantic import BaseModel, Field

from fireside_server.adapters import precompute_degraded_summaries
from fireside_server.composition import open_act_with_reminders
from fireside_server.container import Container
from fireside_server.deps import View, author_view, channel_of_act, get_container, read, view_dep, write
from fireside_server.dto import act_detail_dto, event_dto, j, run_dto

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

    def to_input(self) -> acts_uc.DirectionInput:
        return acts_uc.DirectionInput(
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
    present_seat_ids: list[str]
    title: str | None = None
    scene: SceneIn | None = None
    is_key_act: bool = False


class ActPatch(BaseModel):
    direction: DirectionIn | None = None
    present_seat_ids: list[str] | None = None
    title: str | None = None
    scene: SceneIn | None = None
    is_key_act: bool | None = None


class PlanIn(BaseModel):
    plan: dict[str, Any] | None = None


class HumanTurnIn(BaseModel):
    seat_id: str
    speech: str | None = None
    action: str | None = None


class SkipIn(BaseModel):
    seat_id: str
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
    member_seat_ids: list[str] = Field(default_factory=list)
    cue_level: Literal["none", "observable_cue"] | None = None
    place_hint: str | None = None


class ManualResultIn(BaseModel):
    actor_seat_id: str
    intent: str
    success: bool


class MessageIn(BaseModel):
    text: str
    kind: str | None = None
    seat_id: str | None = None
    result: ManualResultIn | None = None


class CloseIn(BaseModel):
    action_phrase: str | None = None
    cue: str | None = None


class RunRoundsIn(BaseModel):
    rounds: int = 1


class RequestIn(BaseModel):
    kind: Literal["private", "ooc"] = "private"
    with_seat_ids: list[str]
    seat_id: str | None = None


def _scene(s: SceneIn | None) -> Scene | None:
    return Scene(time=s.time, place=s.place, setting=s.setting) if s else None


def _plan(body: PlanIn | None) -> ActPlan | None:
    return from_jsonable(ActPlan, body.plan) if body and body.plan else None


async def _detail(c: Any, act_id: str, view: View, *, with_quote: bool = False) -> dict[str, Any]:
    async with read(c) as u:
        ch_id = await channel_of_act(u, act_id)
        if not view.is_author and view.channel_id != ch_id:
            raise VisibilityDenied("这部剧本不在你的视角里")
        detail = await acts_uc.act_detail(u, act_id)
        q = None
        if with_quote and view.is_author and detail.act.status == "draft":
            try:
                q = await quote_act(u, act_id, gateway=c.gateway, hydration=c.hydration, agents=c.agent_host)
            except Exception:  # noqa: BLE001 - 报价失败不影响详情
                logger.debug("quote for detail failed", exc_info=True)
    return act_detail_dto(detail, is_author=view.is_author, quote=q)


def _submit_run(c: Any, run: Any) -> None:
    c.runner.submit(
        "run",
        lambda: c.run_executor.execute(run.id),
        lock_key=f"branch:{run.branch_id}",
        ref_type="run",
        ref_id=run.id,
        cancel=lambda: c.coordinator.cancel(run.id),
    )


# ------------------------------------------------------------------ 幕
@router.post("/branches/{branch_id}/acts", status_code=201, operation_id="acts_create")
async def open_act(
    branch_id: str,
    body: OpenActIn,
    force: bool = False,
    c: Container = Depends(get_container),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c) as u:
        act, _rec, _rem = await open_act_with_reminders(
            u,
            branch_id=branch_id,
            direction=body.direction.to_input(),
            present_seat_ids=body.present_seat_ids,
            title=body.title,
            scene=_scene(body.scene),
            is_key_act=body.is_key_act,
            force=force,
            parallel_default=c.config.policy.parallel_limit,
        )
    return await _detail(c, act.id, View(principal_id=None, is_guest=False, is_author=True), with_quote=True)


@router.get("/acts/{act_id}", operation_id="acts_get")
async def get_act(act_id: str, c: Container = Depends(get_container), view: View = Depends(view_dep)) -> dict[str, Any]:
    return await _detail(c, act_id, view)


@router.patch("/acts/{act_id}", operation_id="acts_update")
async def patch_act(
    act_id: str, body: ActPatch, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    async with write(c) as u:
        await acts_uc.update_draft(
            u,
            act_id,
            direction=body.direction.to_input() if body.direction else None,
            present_seat_ids=body.present_seat_ids,
            title=body.title,
            scene=_scene(body.scene),
            is_key_act=body.is_key_act,
        )
        if body.direction is not None or body.present_seat_ids is not None:
            from fireside_server.composition import pre_act_reminders_safe

            await pre_act_reminders_safe(u, act_id)
    return await _detail(c, act_id, View(principal_id=None, is_guest=False, is_author=True), with_quote=True)


@router.delete("/acts/{act_id}", status_code=204, operation_id="acts_delete")
async def discard_act(act_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)) -> Response:
    async with write(c) as u:
        await acts_uc.discard_draft(u, act_id)
    return Response(status_code=204)


@router.post("/acts/{act_id}/quote", operation_id="acts_quote")
async def quote(
    act_id: str, body: PlanIn | None = None, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> Any:
    async with read(c) as u:
        return j(
            await quote_act(u, act_id, gateway=c.gateway, hydration=c.hydration, plan=_plan(body), agents=c.agent_host)
        )


@router.post("/acts/{act_id}/runs", status_code=202, operation_id="acts_run")
async def start_run(
    act_id: str, body: PlanIn | None = None, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    async with write(c) as u:
        run = await runs_uc.start_run(u, act_id, plan=_plan(body), max_rounds=c.config.rehearsal.max_rounds)
    _submit_run(c, run)
    return run_dto(run)


@router.post("/acts/{act_id}/summary", status_code=202, operation_id="acts_summarize")
async def regenerate_summary(
    act_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    async with write(c) as u:
        run = await runs_uc.start_run(u, act_id, summary_only=True)
    h = c.runner.submit(
        "summary",
        lambda: c.run_executor.execute(run.id),
        lock_key=f"branch:{run.branch_id}",
        ref_type="run",
        ref_id=run.id,
        cancel=lambda: c.coordinator.cancel(run.id),
    )
    return {"task_id": h.task_id, "run_id": run.id}


@router.post("/acts/{act_id}/narration", status_code=201, operation_id="acts_narrate")
async def narrate(
    act_id: str, body: TextIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    async with write(c) as u:
        e = await acts_uc.narrate(u, act_id, body.text)
    return event_dto(e)


@router.post("/acts/{act_id}/redo", operation_id="acts_redo")
async def redo(act_id: str, c: Container = Depends(get_container), view: View = Depends(author_view)) -> dict[str, Any]:
    async with write(c) as u:
        await acts_uc.redo(u, act_id)
    return await _detail(c, act_id, view)


@router.post("/acts/{act_id}/commit", operation_id="acts_commit")
async def commit(
    act_id: str, c: Container = Depends(get_container), view: View = Depends(author_view)
) -> dict[str, Any]:
    phrases, cues = c.config.channel.action_phrases, c.config.channel.cue_words
    async with read(c) as u:
        pre = await precompute_degraded_summaries(u, c.action_classifier, act_id, phrases=phrases, cues=cues)
    async with write(c) as u:
        await acts_uc.commit_act(u, act_id, classifier=pre, phrases=phrases, cues=cues)
    c.after_commit(act_id)
    return await _detail(c, act_id, view)


@router.post("/acts/{act_id}/directions/suggest", operation_id="acts_suggest")
async def suggest(
    act_id: str, body: SuggestIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    async with read(c) as u:
        values, digest, ctx = await sug_uc.gather(u, act_id, body.axis)
    return {
        "axis": body.axis,
        "suggestions": sug_uc.suggest_directions(c.agents.assistant, body.axis, values, digest, ctx),
    }


@router.post("/branches/{branch_id}/advance", operation_id="acts_advance")
async def advance(
    branch_id: str, body: AdvanceIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> Any:
    if body.dry_run:
        async with read(c) as u:
            return j(await adv_uc.quote_advance(u, branch_id, body.acts, gateway=c.gateway))
    async with write(c) as u:
        task = await adv_uc.create_advance(
            u, branch_id, acts=body.acts, budget_usd_micros=body.budget_usd_micros, auto_commit=body.auto_commit
        )
    c.runner.submit(
        "advance",
        lambda: c.advance_executor.execute(task.id),
        lock_key=f"branch:{branch_id}",
        ref_type="advance",
        ref_id=task.id,
        task_id=task.id,
        cancel=lambda: c.coordinator.cancel(f"advance:{task.id}"),
    )
    return JSONResponse({"task_id": task.id, **j(task)}, status_code=202)


# ------------------------------------------------------------------ run
@router.get("/runs/{run_id}", operation_id="acts_run_get")
async def get_run(run_id: str, c: Container = Depends(get_container), view: View = Depends(view_dep)) -> dict[str, Any]:
    async with read(c) as u:
        r = await runs_uc.get_run(u, run_id)
    return run_dto(r, is_author=view.is_author)


@router.post("/runs/{run_id}/cancel", operation_id="acts_cancel")
async def cancel_run(
    run_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    async with write(c) as u:
        r = await runs_uc.request_cancel(u, run_id, c.coordinator)
    return run_dto(r)


@router.post("/runs/{run_id}/human-turn", operation_id="acts_human_turn")
async def human_turn(
    run_id: str, body: HumanTurnIn, c: Container = Depends(get_container), view: View = Depends(view_dep)
) -> dict[str, Any]:
    if not view.is_author and view.seat_id != body.seat_id:
        raise VisibilityDenied("只能替自己的席位出手")
    async with write(c) as u:
        r = await runs_uc.human_turn(u, run_id, body.seat_id, speech=body.speech, action=body.action)
    c.coordinator.signal(run_id, "human_done", body.seat_id)
    return run_dto(r, is_author=view.is_author)


@router.post("/runs/{run_id}/skip-turn", operation_id="acts_skip_turn")
async def skip_turn(
    run_id: str, body: SkipIn, c: Container = Depends(get_container), view: View = Depends(view_dep)
) -> dict[str, Any]:
    if not view.is_author and view.seat_id != body.seat_id:
        raise VisibilityDenied("只能替自己的席位跳过")
    async with write(c) as u:
        r = await runs_uc.skip_turn(u, run_id, body.seat_id, body.mode)
    c.coordinator.signal(run_id, body.mode, body.seat_id)
    return run_dto(r, is_author=view.is_author)


# ------------------------------------------------------------------ 子 channel
@router.post("/acts/{act_id}/sub-channels", status_code=201, operation_id="subchannels_create")
async def open_sub(
    act_id: str, body: SubChannelIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    async with write(c) as u:
        ch_id = await channel_of_act(u, act_id)
        s = await ch_events.open_sub_channel(
            u,
            RepoCastProvider(u),
            channel_id=ch_id,
            act_id=act_id,
            kind=body.kind,
            member_seat_ids=body.member_seat_ids,
            cue_level=body.cue_level,
            place_hint=body.place_hint,
            opened_by="agent_request" if body.kind == "private" and await _has_request(u, act_id) else "driver",
        )
    return j(s)


async def _has_request(u: Any, act_id: str) -> bool:
    return bool(await cq.requests(u, act_id))


@sub_router.get("/sub-channels/{sub_id}", operation_id="subchannels_get")
async def get_sub(sub_id: str, c: Container = Depends(get_container), view: View = Depends(view_dep)) -> dict[str, Any]:
    async with read(c) as u:
        d = await cq.sub_channel_detail(u, sub_id, as_seat=None if view.is_author else view.seat_id)
    return {**j(d.sub_channel), "events": [event_dto(e) for e in d.events]}


@sub_router.post("/sub-channels/{sub_id}/messages", status_code=201, operation_id="subchannels_message")
async def post_message(
    sub_id: str, body: MessageIn, c: Container = Depends(get_container), view: View = Depends(view_dep)
) -> dict[str, Any]:
    async with write(c) as u:
        s = await u.sub_channels.get(sub_id)
        if s is None:
            raise NotFound("sub_channel", sub_id)
        cast = RepoCastProvider(u)
        if view.is_author and body.seat_id is None:
            if body.result is not None:
                import fireside_adjudication as adj

                channel = await u.channels.get(s.channel_id)
                if channel is None:
                    raise NotFound("channel", s.channel_id)
                settings = channel.settings
                res = await adj.manual_adjudicate(
                    u,
                    cast,
                    RepoEntityProbe(u),
                    channel_id=s.channel_id,
                    act_id=s.act_id,
                    actor_seat_id=body.result.actor_seat_id,
                    intent=body.result.intent,
                    success=body.result.success,
                    note=body.text,
                    reveal=settings.adjudication.reveal,
                )
                return {
                    "process_event": event_dto(await u.events.get(res.process_event_id)),
                    "result_event": event_dto(await u.events.get(res.result_event_id)),
                }
            kind = body.kind or {"director": "direction_note", "adjudication": "adjudication_process"}.get(
                s.kind, "narration"
            )
            e = await ch_events.append_event(
                u,
                cast,
                channel_id=s.channel_id,
                act_id=s.act_id,
                kind=kind,
                author=Author.driver() if kind != "adjudication_process" else Author.driver(),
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
        e = await ch_events.append_event(
            u,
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
    sub_id: str, body: CloseIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    phrases, cues = c.config.channel.action_phrases, c.config.channel.cue_words
    pre = None
    if body.action_phrase not in phrases:
        async with read(c) as u:
            pre = await precompute_degraded_summaries(u, c.action_classifier, sub_id=sub_id, phrases=phrases, cues=cues)
    async with write(c) as u:
        s, summ = await ch_events.close_sub_channel(
            u,
            RepoCastProvider(u),
            RepoEntityProbe(u),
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
    sub_id: str, body: RunRoundsIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    async with write(c) as u:
        s = await u.sub_channels.get(sub_id)
        if s is None:
            raise NotFound("sub_channel", sub_id)
        run = await runs_uc.start_run(u, s.act_id, sub_channel_id=sub_id, rounds=body.rounds)
    _submit_run(c, run)
    return run_dto(run)


@router.get("/acts/{act_id}/requests", operation_id="subchannels_requests")
async def list_requests(
    act_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> list[dict[str, Any]]:
    async with read(c) as u:
        return [event_dto(e) for e in await cq.requests(u, act_id)]


@router.post("/acts/{act_id}/requests", status_code=201, operation_id="subchannels_request_create")
async def create_request(
    act_id: str, body: RequestIn, c: Container = Depends(get_container), view: View = Depends(view_dep)
) -> dict[str, Any]:
    seat_id = view.seat_id if not view.is_author else body.seat_id
    if not seat_id:
        raise ValidationError("需要以某个席位的身份申请")
    async with write(c) as u:
        ch_id = await channel_of_act(u, act_id)
        e = await ch_events.request_sub_channel(
            u,
            RepoCastProvider(u),
            RepoEntityProbe(u),
            channel_id=ch_id,
            act_id=act_id,
            requester_seat_id=seat_id,
            kind=body.kind,
            with_seat_ids=body.with_seat_ids,
        )
    return event_dto(e)
