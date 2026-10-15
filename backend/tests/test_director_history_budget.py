"""导演前幕历史按有效模型窗口收窄，零网络与模型调用。"""

from dataclasses import replace

import pytest
from fireside_agents.application import AgentProfileService, AgentTemplateService
from fireside_agents.contracts import StateDigest
from fireside_agents.roles import DirectorInstance
from fireside_channel.application import ChannelEventService
from fireside_channel.domain.model import Author, Content
from fireside_llm import CallContext, UsageQuery
from fireside_rehearsal.agents.hosted import HostedDirectorAgent
from fireside_rehearsal.application import ActService, RunService
from fireside_rehearsal.application.acts import DirectionInput
from fireside_rehearsal.application.cast import RepoCastProvider
from fireside_rehearsal.domain.model import Direction
from fireside_server import Container, load_settings
from fireside_server.composition import CompositionService
from fireside_store import transaction_scope
from fireside_timeline.application import TimelineService


class CapturingDirector:
    def __init__(self):
        self.digests = []

    async def instruct(self, direction, digest, seat, attribution, *, on_draft=None):
        self.digests.append(digest)
        return "续接前幕已经发生的事。"

    async def pick_next(self, digest, candidates, attribution):
        return candidates[0].seat_id


@pytest.mark.parametrize("execution_context", ["", "EXECUTION-ONLY: 本阶段只有指定席位可行动。"])
async def test_hosted_director_receives_execution_context_with_recipient_scoped_tools(
    tmp_path, monkeypatch, execution_context
):
    c = Container(load_settings([], home=tmp_path, overrides={"model": "test", "memory": {"prewarm": False}}))
    await c.start()
    try:
        ids, _ = await (await c.load(CompositionService)).install_sample("gray-harbor", fresh=True)
        executor = await c.run_executor()
        seat = (await executor.digest_service.seat_infos(ids.channel_id))[0]
        digest = StateDigest(scene="公开场合", director_execution_context=execution_context)
        captured = []

        async def capture_instruction(self, direction, placeholders, digest_text, recipient, deps, *, on_text=None):
            captured.append((direction, digest_text, recipient, deps.author_lens.recipient_entity_id))
            return "从自己可执行的意图行动。"

        monkeypatch.setattr(DirectorInstance, "instruct", capture_instruction)
        note = await (await c.load(HostedDirectorAgent)).instruct(
            Direction(text="原方向"),
            digest,
            seat,
            CallContext(channel_id=ids.channel_id, world_id=ids.world_id, act_id=ids.act_id),
        )
        assert note == "从自己可执行的意图行动。"
        assert captured == [("原方向", digest.director_text(), seat, seat.entity_id)]
        assert "EXECUTION-ONLY" not in digest.as_text()
        assert not await c.repos.usage.list(UsageQuery())
    finally:
        await c.shutdown()


@pytest.mark.parametrize(
    ("profile_model", "key_act", "full_prompt", "expected_model", "expected_window"),
    [
        (None, False, False, "test:director-template-window", 6000),
        ("test:director-profile-window", False, False, "test:director-profile-window", 3500),
        ("test:director-profile-window", True, False, "test:director-key-window", 2200),
        ("test:director-tiny-window", False, True, "test:director-tiny-window", 768),
    ],
)
async def test_director_history_uses_effective_window_and_never_spends_exhausted_budget(
    tmp_path, monkeypatch, profile_model, key_act, full_prompt, expected_model, expected_window
):
    c = Container(
        load_settings(
            [],
            home=tmp_path,
            overrides={
                "model": "test",
                "memory": {"prewarm": False},
                "llm": {"limits": {"default_max_output_tokens": 256}},
                "rehearsal": {"reserve_for_output": 256},
            },
        )
    )
    await c.start()
    try:
        base = c.gateway.catalog.require("test:default")
        for model, window in (
            ("test:director-template-window", 6000),
            ("test:director-profile-window", 3500),
            ("test:director-key-window", 2200),
            ("test:director-tiny-window", 768),
            ("test:actor-unrelated-window", 200_000),
        ):
            c.gateway.catalog.register(replace(base, id=model, context_window=window, max_output_tokens=256))
        ids, _ = await (await c.load(CompositionService)).install_sample("gray-harbor", fresh=True)
        seat = next(s for s in await c.repos.seats.by_channel(ids.channel_id) if s.entity_id)
        acts = await c.load(ActService)
        async with transaction_scope():
            await (await c.load(AgentTemplateService)).update_template(
                "director", model="test:director-template-window", key_act_model="test:director-key-window"
            )
            if profile_model:
                await (await c.load(AgentProfileService)).upsert_profile(
                    ids.channel_id, role="director", model=profile_model
                )
            # 收令演员配置不同模型，不应替代导演模型或窗口。
            await (await c.load(AgentProfileService)).upsert_profile(
                ids.channel_id, role="actor", seat_id=seat.id, model="test:actor-unrelated-window"
            )
            events = await c.load(ChannelEventService)
            cast = await c.load(RepoCastProvider)
            for i in range(100):
                await events.append_event(
                    cast,
                    channel_id=ids.channel_id,
                    act_id=ids.act_id,
                    kind="speech",
                    author=Author.seat(seat.id),
                    content=Content(text=f"OLD-{i:03}:" + "这件事已经向在场的人公开说明。" * 20),
                )
            await (await c.load(TimelineService)).commit_apply(ids.act_id)
            current, _ = await acts.open_act(
                branch_id=ids.branch_id,
                direction=DirectionInput(text="续接前幕" + ("已有正文占满模型窗口。" * 1000 if full_prompt else "")),
                present_seat_ids=(seat.id,),
                is_key_act=key_act,
            )
            run = await (await c.load(RunService)).start_run(current.id)

        executor = await c.run_executor()
        director = CapturingDirector()
        executor.director = director
        ld = await executor._load(run)
        digest = await executor.digest_service.build_digest(current.id)
        info = ld.infos[seat.id]
        original = await executor.digest_service.recipient_digest(current.id, info, digest)
        resolved = []
        counted_models = []
        counted_texts = []
        resolve_model = c.gateway.resolve_model
        estimate_tokens = c.gateway.estimate_tokens

        def capture_resolution(purpose, ctx):
            spec = resolve_model(purpose, ctx)
            if purpose == "director_instruct":
                resolved.append(spec)
            return spec

        def capture_count(text, model_id=None):
            counted_models.append(model_id)
            counted_texts.append(text)
            return estimate_tokens(text, model_id)

        monkeypatch.setattr(c.gateway, "resolve_model", capture_resolution)
        monkeypatch.setattr(c.gateway, "estimate_tokens", capture_count)
        # 真正调用生产_direct路径，但指令由确定性替身返回，绝不进入文本模型。
        await executor._direct(run, ld, digest, (seat.id,))
        assert [(spec.id, spec.context_window) for spec in resolved] == [(expected_model, expected_window)]
        assert counted_models and set(counted_models) == {expected_model}
        assert len(director.digests) == 1
        scoped = director.digests[0]
        assert "主场可行动席位" in scoped.director_execution_context
        assert any(scoped.director_execution_context in text for text in counted_texts)
        assert scoped.director_execution_context not in scoped.as_text()
        assert len(scoped.history_text()) <= 6000
        assert scoped.visible_history_omitted_events >= original.visible_history_omitted_events
        assert "OLD-099" in scoped.history_text() or scoped.visible_history_suppressed
        assert scoped.current_act_events == original.current_act_events

        effective = await executor.agent_models.effective(ids.channel_id, "director")
        fixed_text = "\n".join(
            (
                effective.system_prompt(DirectorInstance.BASE),
                ld.record.direction.text,
                "；".join(p.function for p in ld.record.direction.placeholders),
                info.name,
                info.persona,
                replace(scoped, visible_history_events=(), visible_history_omitted_events=0).director_text(),
            )
        )
        available = max(0, expected_window - 256 - estimate_tokens(fixed_text, expected_model) - 1024)
        assert estimate_tokens(scoped.history_text(), expected_model) <= available
        if not full_prompt:
            assert (
                estimate_tokens(fixed_text, expected_model) + estimate_tokens(scoped.history_text(), expected_model)
                <= expected_window - 256 - 1024
            )
        if full_prompt:
            assert estimate_tokens(fixed_text, expected_model) > expected_window - 256
            assert scoped.visible_history_suppressed
            assert scoped.visible_history_events == ()
            assert scoped.visible_history_omitted_events == 100
            assert scoped.history_text() == ""
            assert "前幕可见历史" not in scoped.as_text()
        elif expected_window < 6000:
            assert len(scoped.history_text()) < len(original.history_text())
        assert not await c.repos.usage.list(UsageQuery())
    finally:
        await c.shutdown()
