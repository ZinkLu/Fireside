"""真实 HTTP preview → hydration → AgentHost/ActorInstance → Test 提供方的历史原文补充。"""

from dataclasses import replace

import pytest
from fireside_channel.application import ChannelEventService
from fireside_channel.domain.model import Author, Content
from fireside_kernel.context import write_transaction
from fireside_llm import _pai
from fireside_llm.testing import TestProviderControl
from fireside_memory import HydrationService
from fireside_rehearsal.application import RepoCastProvider, RepoEntityProbe
from fireside_rehearsal.domain.model import ActRecord
from fireside_store import transaction_scope
from fireside_timeline.application import TimelineService

API = "/api/v1"
ORIGINAL = "我那晚在北门清点木箱。\n至于别人信不信，这只是我的说法。"
HIDDEN = "北门木箱的暗格里有 HIDDEN_PRIVATE_SENTINEL，别告诉外人。"


class OmittingDistiller:
    prompt_version = "actor-history-omission"

    def __init__(self):
        self.inputs = []

    def model_for(self, attribution):
        return "test:omitting-distill"

    async def distill(self, segment, attribution):
        assert not write_transaction.get()
        self.inputs.append(segment)
        return "几人谈过旧事。"


class OmittingMonologuer:
    prompt_version = "actor-history-omission"

    def __init__(self):
        self.inputs = []

    def model_for(self, attribution):
        return "test:omitting-monologue"

    async def rewrite(self, distilled, profile, attribution):
        assert not write_transaction.get()
        self.inputs.append(distilled)
        return "我记得几人谈过旧事。"


@pytest.fixture(autouse=True)
def _reset_provider():
    TestProviderControl.reset()
    yield
    TestProviderControl.reset()


async def _prepare(container, sample, seats):
    events = await container.load(ChannelEventService)
    cast = await container.load(RepoCastProvider)
    timeline = await container.load(TimelineService)
    actor, speaker, other = seats[:3]
    async with transaction_scope():
        source = await events.append_event(
            cast,
            channel_id=sample["channel_id"],
            act_id=sample["act_id"],
            kind="speech",
            author=Author.seat(speaker["id"]),
            content=Content(text=ORIGINAL),
        )
        private = await events.open_sub_channel(
            cast,
            channel_id=sample["channel_id"],
            act_id=sample["act_id"],
            kind="private",
            member_seat_ids=(speaker["id"], other["id"]),
        )
        hidden = await events.append_event(
            cast,
            channel_id=sample["channel_id"],
            act_id=sample["act_id"],
            kind="speech",
            author=Author.seat(speaker["id"]),
            content=Content(text=HIDDEN),
            sub_channel_id=private.id,
        )
        await events.close_all_open_sub_channels(cast, await container.load(RepoEntityProbe), sample["act_id"])
        await timeline.commit_apply(sample["act_id"])
        current = await timeline.open_draft(sample["branch_id"])
        await container.repos.act_records.save(
            ActRecord(act_id=current.id, present_seat_ids=tuple(seat["id"] for seat in seats))
        )
        question = await events.append_event(
            cast,
            channel_id=sample["channel_id"],
            act_id=current.id,
            kind="speech",
            author=Author.seat(actor["id"]),
            content=Content(text="再说说北门木箱那件事。"),
        )
    assert actor["id"] in source.audience_seat_ids and actor["id"] not in hidden.audience_seat_ids
    # 只替换摘要模型端口，使用原 HydrationService、真实仓储、缓存、预算和 token counter。
    distiller, monologuer = OmittingDistiller(), OmittingMonologuer()
    hydration = replace(await HydrationService.construct(container), distiller=distiller, monologuer=monologuer)
    container.provide(HydrationService, hydration)
    speaker_name = (await container.repos.entities.get(speaker["entity_id"])).name
    return source, hidden, question, current, speaker_name, hydration, distiller, monologuer


async def _snapshot(container, world_id, act_ids):
    return await container.repos.events.by_acts(act_ids), await container.repos.facts.by_world(world_id)


def test_http_actor_preview_receives_only_source_preserving_history_supplement(client, monkeypatch):
    installed = client.post(f"{API}/samples/gray-harbor/install")
    assert installed.status_code == 201, installed.text
    sample = installed.json()
    cid = sample["channel_id"]
    response = client.get(f"{API}/channels/{cid}/seats")
    assert response.status_code == 200, response.text
    seats = [seat for seat in response.json() if seat["role"] == "character"]
    actor = seats[0]
    configured = client.put(
        f"{API}/channels/{cid}/agents",
        json={"role": "actor", "seat_id": actor["id"], "monologue": {"mode": "off"}},
    )
    assert configured.status_code == 200, configured.text
    source, hidden, question, current, speaker_name, hydration, distiller, monologuer = client.portal.call(
        _prepare, client.container, sample, seats
    )
    act_ids = [sample["act_id"], current.id]
    before = client.portal.call(_snapshot, client.container, sample["world_id"], act_ids)
    observed_contexts = []
    actual_actor_prompts = []
    hydrate = hydration.hydrate
    request = _pai.MeteredModel.request

    async def capture_context(seat_id, act_id, upto_seq, budget, attribution):
        context = await hydrate(seat_id, act_id, upto_seq, budget, attribution)
        observed_contexts.append((context, budget))
        return context

    async def capture_request(self, messages, model_settings, model_request_parameters):
        if self.metering.purpose == "actor_turn":
            assert not write_transaction.get()
            actual_actor_prompts.append(
                [
                    part.content
                    for message in messages
                    for part in message.parts
                    if part.part_kind == "user-prompt" and isinstance(part.content, str)
                ]
            )
        return await request(self, messages, model_settings, model_request_parameters)

    monkeypatch.setattr(hydration, "hydrate", capture_context)
    monkeypatch.setattr(_pai.MeteredModel, "request", capture_request)
    invoked = client.post(f"{API}/channels/{cid}/agents/invoke", json={"seat_id": actor["id"], "act_id": current.id})
    assert invoked.status_code == 200, invoked.text
    body = invoked.json()
    assert len(observed_contexts) == 1 and actual_actor_prompts
    context, budget = observed_contexts[0]
    assert context.history_recall is not None
    assert context.meta.history_recall_candidates == context.meta.history_recall_matches == 1
    assert context.meta.history_recall_selected == 1 and context.meta.history_recall_omitted == 0
    excerpt = context.history_recall.excerpts[0]
    assert (excerpt.event.id, excerpt.event.act_id, excerpt.event.seq) == (source.id, source.act_id, source.seq)
    assert (excerpt.event.author_kind, excerpt.event.author_seat_id, excerpt.event.speaker) == (
        "seat",
        source.author.seat_id,
        speaker_name,
    )
    assert excerpt.event.kind == "speech" and excerpt.event.text == ORIGINAL
    assert excerpt.act_depth == 1 and excerpt.event.sub_channel_id is None
    assert [event.id for event in context.recent_raw_events] == [question.id]
    raw = context.history_recall.as_text()
    assert all(text in raw for text in (source.id, source.act_id, speaker_name, "[台词·公开]", ORIGINAL))
    assert "其余未展示，不代表未发生" in raw and "台词仅是当时的说法" in raw
    assert "动作记录当时经过，不保证状态延续至今" in raw
    assert HIDDEN not in raw and hidden.id not in raw
    # 故意遗漏的摘要确实生效；原句唯一来源是带出处的历史补充块。
    assert len(distiller.inputs) == len(monologuer.inputs) == 1
    assert ORIGINAL in distiller.inputs[0].transcript()
    assert HIDDEN not in distiller.inputs[0].transcript()
    assert all(ORIGINAL not in text for text in monologuer.inputs)
    assert ORIGINAL not in replace(context, history_recall=None).as_text()
    assert all(ORIGINAL not in block.text for block in context.memory_segments)

    trace_response = client.get(f"{API}/agent-traces/{body['trace']['id']}")
    assert trace_response.status_code == 200, trace_response.text
    trace = trace_response.json()
    assert trace["dry_run"] and trace["purpose"] == "actor_turn" and trace["outcome"] == "ok"
    first_request = next(message for message in trace["messages"] if message["kind"] == "request")
    prompts = [part["content"] for part in first_request["parts"] if part["part_kind"] == "user-prompt"]
    assert len(prompts) == 1 and actual_actor_prompts[0] == prompts
    prompt = prompts[0]
    assert prompt.startswith(context.as_text() + "\n\n")
    assert prompt.count(ORIGINAL) == 1 and raw in prompt
    assert source.id not in prompt.replace(raw, "") and ORIGINAL not in prompt.replace(raw, "")
    assert HIDDEN not in prompt and hidden.id not in prompt
    assert body["inner_monologues"] == []
    # meta 衡量 hydration 全文；演员随后追加名单等固定材料，不能把它与整个请求混为一谈。
    actual_context_tokens = hydration.token_counter.count(context.as_text(), budget.model_id)
    assert body["context_tokens"] == context.meta.tokens_total == actual_context_tokens
    assert sum(context.meta.tokens_by_block.values()) == actual_context_tokens
    assert context.meta.tokens_by_block["history_recall"] == actual_context_tokens - hydration.token_counter.count(
        replace(context, history_recall=None).as_text(), budget.model_id
    )
    assert actual_context_tokens <= budget.context_window - budget.reserve_for_output
    after = client.portal.call(_snapshot, client.container, sample["world_id"], act_ids)
    assert after == before, "dry_run 不应新增剧情事件或把人物自述写成事实"
    assert [call["purpose"] for call in TestProviderControl.history()] == ["actor_turn"]
