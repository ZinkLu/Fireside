"""The channel judge with a decision model: the threshold, the LLM review, failures, privacy and traces."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import httpx
import pytest
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llmkit.errors import ProviderRejected, ProviderTransient

from fireside.agents.config import AgentsConfig
from fireside.agents.host import AgentHost
from fireside.llm.config import (
    DecisionModelConfig,
    DecisionModelsConfig,
    LlmConfig,
    ModelDefaults,
    ProviderConfig,
    RetryConfig,
)
from fireside.llm.gateway import build_gateway
from fireside.llm.secrets import InMemorySecretsStore
from fireside.llm.testing import TestProviderControl
from fireside.models.agents import AgentTrace
from fireside.models.llm import DecisionRequest, Purpose, UsageQuery
from fireside.models.play import GmAction, SpeakAction
from fireside.play.prompts import CHANNEL_JUDGE_BASE, CHANNEL_JUDGE_REVIEW
from fireside.play.service.channel import REASONS, ChannelService
from fireside.store.orm.transaction import transaction_scope
from tests.support.env import SECRET, SELF_NOTE, WORLD_FACT

KEY = "ts-test-key-0002"
GM = GmAction()
CONTEXT_KEYS = {"scene", "on_scene", "speaker", "turn", "next", "queue"}


@dataclass
class Sink:
    traces: list[AgentTrace] = field(default_factory=list)

    async def record(self, trace: AgentTrace) -> None:
        self.traces.append(trace)

    def decision(self) -> AgentTrace:
        (trace,) = [t for t in self.traces if t.loop == "decision_model"]
        return trace

    def reviews(self) -> list[AgentTrace]:
        return [t for t in self.traces if t.loop != "decision_model"]


def jev(p_intervene: float, reason: str = "table_dialogue", *, model: str = "default", tokens: int = 900) -> dict:
    """A System One answer: the floor at this probability of an intervention, and one dominant reason."""
    others = round(0.3 / (len(REASONS) - 1), 6)
    reasons = {code: (1 - others * (len(REASONS) - 1)) if code == reason else others for code in REASONS}
    return {
        "model": model,
        "answers": {
            "floor": {
                "type": "choice",
                "choice": "gm_intervene" if p_intervene > 0.5 else "continue_queue",
                "confidence": round(abs(p_intervene - 0.5) * 2, 6),
                "probabilities": {"gm_intervene": p_intervene, "continue_queue": round(1 - p_intervene, 6)},
            },
            "reason": {"type": "choice", "choice": reason, "confidence": 0.55, "probabilities": reasons},
        },
        "usage": {"input_tokens": tokens, "output_tokens": 0},
    }


def lane(threshold: float, **llm: object) -> LlmConfig:
    return LlmConfig(
        providers={"typesafe": ProviderConfig(kind="typesafe")},
        decision_models=DecisionModelsConfig(
            channel_judge=DecisionModelConfig(
                provider="typesafe", model="jev-1.14.0", intervention_threshold=threshold, price_in=42_000
            )
        ),
        retry=RetryConfig(jitter=0),
        **llm,
    )


async def _laned(bench, monkeypatch, config: LlmConfig, *, transport=None) -> Sink:
    """Give the channel judge its own gateway with a decision model, recording its traces."""
    gateway = build_gateway(
        config,
        repos=bench.env.repos,
        transaction=transaction_scope,
        clock=bench.env.clock,
        secrets=InMemorySecretsStore({"typesafe": KEY}),
        transport=transport,
        sleep=lambda seconds: None,
    )
    sink = Sink()
    channel = await bench.env.load(ChannelService)  # The container keeps one instance, which bench.step loads.
    monkeypatch.setattr(channel, "agent_host", AgentHost(gateway, traces=sink, config=AgentsConfig()))
    return sink


@pytest.fixture
def offline_lane(bench, monkeypatch):
    async def make(threshold: float = 0.5) -> Sink:
        return await _laned(bench, monkeypatch, lane(threshold, model="test"))

    return make


class Recorder:
    """The decision model's and the reviewing LLM's offline answers, and what each was asked."""

    def __init__(self, *answers: dict | Exception, review: str | Exception | None = None) -> None:
        self.answers = list(answers)
        self.asked: list[DecisionRequest] = []
        self.review = review
        self.reviewed: list[tuple[str, dict]] = []
        TestProviderControl.register_decision_responder(Purpose.channel_judge.value, self.decide)
        TestProviderControl.register_responder(Purpose.channel_judge, self.rule)

    def decide(self, request: DecisionRequest) -> dict:
        self.asked.append(request)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def rule(self, messages, seed) -> str:
        self.reviewed.append((messages[0].content, json.loads(messages[-1].content)))
        if isinstance(self.review, Exception):
            raise self.review
        if self.review is None:
            raise AssertionError("the LLM judge was not expected to run")
        return self.review


async def _spoken(bench):
    """Open a table where Mara has spoken and Quinn waits: the judge owes a ruling on Mara's turn."""
    game = await bench.open()
    seats = await bench.seats(game.id)
    assert await bench.step(game.id) == "gm"
    assert await bench.step(game.id) == "seat"
    spoken = await bench.games.game(game.id)
    assert spoken.floor_queue == (SpeakAction(seat_id=seats["Quinn"].id), GM) and spoken.channel.unjudged_seq > 0
    return game, seats


@pytest.mark.parametrize("p_intervene", [0.2, 0.5])
async def test_at_or_below_the_threshold_the_queue_goes_on_without_the_llm(bench, offline_lane, p_intervene):
    sink = await offline_lane(0.5)
    game, seats = await _spoken(bench)
    recorder = Recorder(jev(p_intervene, "table_dialogue"))
    assert await bench.step(game.id) == "judge"
    after = await bench.games.game(game.id)
    assert after.floor_queue == (SpeakAction(seat_id=seats["Quinn"].id), GM)
    assert (after.channel.unjudged_seq, after.channel.paused_queue, after.channel.judge_reason) == (0, (), "")
    assert recorder.reviewed == [] and len(recorder.asked) == 1
    trace = sink.decision()
    assert sink.reviews() == []
    assert trace.output is not None
    assert trace.output["escalated"] is False
    assert (trace.output["intervene_probability"], trace.output["threshold"]) == (p_intervene, 0.5)
    assert trace.output["reason"] == "table_dialogue"
    assert trace.output["final"]["decision"] == "continue_queue"
    assert trace.output["final"]["by"] == "decision_model"
    assert trace.output["final"]["reason"].endswith(REASONS["table_dialogue"])
    assert trace.output["review_trace"] is None
    # The queue goes on to Quinn, who is next.
    assert await bench.step(game.id) == "seat"


async def test_above_the_threshold_the_llm_reviews_the_turn_with_the_evidence(bench, offline_lane):
    sink = await offline_lane(0.5)
    game, seats = await _spoken(bench)
    ruling = json.dumps({"decision": "gm_intervene", "reason": "Mara raises a lantern into the unknown passage."})
    recorder = Recorder(jev(0.51, "uncertain_outcome"), review=ruling)
    assert await bench.step(game.id) == "judge"

    after = await bench.games.game(game.id)
    assert after.floor_queue == (GM,)
    assert after.channel.paused_queue == (SpeakAction(seat_id=seats["Quinn"].id),)
    assert after.channel.judge_reason == "Mara raises a lantern into the unknown passage."

    ((instructions, prompt),) = recorder.reviewed
    assert instructions == f"{CHANNEL_JUDGE_BASE}\n\n{CHANNEL_JUDGE_REVIEW}"
    (asked,) = recorder.asked
    # The reviewer reads the same context the decision model read, and the decision model's evidence beside it.
    assert set(prompt) == {*CONTEXT_KEYS, "decision_model"}
    assert {key: prompt[key] for key in CONTEXT_KEYS} == asked.state
    evidence = prompt["decision_model"]
    assert evidence["model"] == "test:default"
    assert evidence["choice"] == "gm_intervene"
    assert evidence["intervene_probability"] == 0.51 and evidence["threshold"] == 0.5
    assert evidence["probabilities"] == {"gm_intervene": 0.51, "continue_queue": 0.49}
    assert evidence["confidence"] == pytest.approx(0.02)
    assert evidence["reason"] == "uncertain_outcome"
    assert evidence["reason_detail"] == REASONS["uncertain_outcome"]
    assert evidence["reason_probability"] == pytest.approx(0.7) and evidence["reason_confidence"] == 0.55

    trace = sink.decision()
    (review,) = sink.reviews()
    assert trace.output is not None and review.output is not None
    assert trace.output["escalated"] is True
    assert trace.output["final"] == {
        "decision": "gm_intervene",
        "reason": "Mara raises a lantern into the unknown passage.",
        "by": "review",
    }
    assert trace.output["review_trace"] == review.id
    assert review.output["_context"] == {"stage": "review", "decision_trace": trace.id}
    assert review.purpose == trace.purpose == Purpose.channel_judge.value


async def test_the_review_may_let_a_flagged_turn_go_on(bench, offline_lane):
    sink = await offline_lane(0.3)
    game, seats = await _spoken(bench)
    ruling = json.dumps({"decision": "continue_queue", "reason": "Mara only studies the passage; Quinn answers."})
    Recorder(jev(0.9, "uncertain_outcome"), review=ruling)
    assert await bench.step(game.id) == "judge"
    after = await bench.games.game(game.id)
    assert after.floor_queue == (SpeakAction(seat_id=seats["Quinn"].id), GM)
    assert after.channel.paused_queue == ()
    trace = sink.decision()
    assert trace.output is not None
    assert trace.output["final"]["decision"] == "continue_queue" and trace.output["final"]["by"] == "review"


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        ({"model": "default"}, "E_MODEL_OUTPUT_INVALID"),
        (ProviderTransient("test", "overloaded", status=529), "E_PROVIDER_REJECTED"),
        (ProviderRejected("test", "bad key", status=401, reason="auth"), "E_PROVIDER_REJECTED"),
        (ProviderTransient("test", "timeout", kind="timeout"), "E_PROVIDER_UNAVAILABLE"),
    ],
    ids=["malformed", "overloaded", "rejected", "timed-out"],
)
async def test_a_failed_decision_model_hands_the_floor_to_the_gm_and_never_the_llm(bench, offline_lane, failure, error):
    sink = await offline_lane(0.5)
    game, seats = await _spoken(bench)
    quinn = seats["Quinn"]
    recorder = Recorder(failure)
    assert await bench.step(game.id) == "judge"

    held = await bench.games.game(game.id)
    assert held.floor_queue == (GM,)
    assert held.channel.paused_queue == (SpeakAction(seat_id=quinn.id),)
    assert held.channel.unjudged_seq == 0
    assert held.channel.judge_reason.startswith("The decision model failed (")
    assert held.channel.judge_reason.endswith("); handing the floor to the GM.")
    # The reviewing LLM never stands in for the decision model.
    assert recorder.reviewed == []
    trace = sink.decision()
    assert sink.reviews() == []
    assert trace.outcome == "failed" and trace.error is not None and trace.error.startswith(error)
    assert trace.output is not None
    assert trace.output["threshold"] == 0.5 and trace.output["floor"] is None
    assert trace.output["final"]["by"] == "failure"
    assert trace.requests == len(recorder.asked) and trace.requested_model == "test:default"

    # The GM takes the floor with the failure in view and gives it back; no turn is lost or repeated.
    prompts: list[dict] = []

    def gm(messages, seed):
        if messages[-1].content.startswith('{"beat"'):
            prompts.append(json.loads(messages[-1].content))
            return json.dumps({"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": ["Quinn"]}})
        return "The GM steps in after the decision model failed."

    TestProviderControl.register_responder(Purpose.gm_turn, gm)
    assert await bench.step(game.id) == "gm"
    assert prompts[0]["paused_queue"] == ["Quinn"]
    assert prompts[0]["judge_reason"] == held.channel.judge_reason
    assert (await bench.games.game(game.id)).floor_queue == (SpeakAction(seat_id=quinn.id), GM)


async def test_a_failed_review_hands_the_floor_to_the_gm(bench, offline_lane):
    sink = await offline_lane(0.5)
    game, seats = await _spoken(bench)
    Recorder(jev(0.8, "force"), review="I cannot decide.")
    assert await bench.step(game.id) == "judge"
    held = await bench.games.game(game.id)
    assert held.floor_queue == (GM,) and held.channel.paused_queue == (SpeakAction(seat_id=seats["Quinn"].id),)
    assert "channel judge failed" in held.channel.judge_reason.lower()
    trace = sink.decision()
    assert trace.output is not None
    assert trace.output["escalated"] is True and trace.output["final"]["by"] == "failure"
    assert trace.output["review_trace"] is None


@pytest.mark.parametrize("stage", ["decision", "review"])
async def test_an_interrupted_ruling_leaves_the_turn_owed(bench, offline_lane, stage):
    sink = await offline_lane(0.5)
    game, seats = await _spoken(bench)
    stop = DomainError(ErrorCode.E_INTERRUPTED, "The server stopped mid-ruling.")
    if stage == "decision":
        recorder = Recorder(stop, jev(0.1))
    else:
        recorder = Recorder(jev(0.9), review=stop)
    before = await bench.games.game(game.id)
    with pytest.raises(DomainError) as stopped:
        await bench.step(game.id)
    assert stopped.value.code == ErrorCode.E_INTERRUPTED
    held = await bench.games.game(game.id)
    assert (held.floor_queue, held.channel) == (before.floor_queue, before.channel)
    assert sink.decision().outcome == "cancelled"
    assert sink.decision().output["final"] is None

    # The next step judges the same turn again in full, then the queue goes on.
    sink.traces.clear()
    recorder.answers, recorder.review = [jev(0.1)], None
    assert await bench.step(game.id) == "judge"
    assert recorder.asked[-1] == recorder.asked[0]
    after = await bench.games.game(game.id)
    assert after.floor_queue == (SpeakAction(seat_id=seats["Quinn"].id), GM) and after.channel.unjudged_seq == 0


async def test_without_a_decision_model_the_judge_asks_its_llm_as_before(bench, monkeypatch):
    sink = await _laned(bench, monkeypatch, LlmConfig(model="test"))
    game, _ = await _spoken(bench)
    recorder = Recorder(jev(0.9), review=json.dumps({"decision": "continue_queue", "reason": "They are talking."}))
    assert await bench.step(game.id) == "judge"
    assert recorder.asked == []
    ((instructions, prompt),) = recorder.reviewed
    assert instructions == CHANNEL_JUDGE_BASE
    assert set(prompt) == CONTEXT_KEYS
    (trace,) = sink.traces
    assert trace.loop != "decision_model" and trace.output is not None and "_context" not in trace.output


async def test_the_decision_model_reads_only_the_public_turn_context(bench, offline_lane):
    await offline_lane(0.5)
    game = await bench.open()
    seats = await bench.seats(game.id)
    mara, quinn, gm = seats["Mara"], seats["Quinn"], seats["GM"]
    assert await bench.step(game.id) == "gm"
    whisper = "A private word: the ferryman is lying."
    clue = "The lantern oil is laced with salt."
    note = "Mara suspects the harbor master."
    async with bench.env.write():
        await bench.table.whisper(game.id, mara.id, whisper, sender=gm.id)
        await bench.table.reveal(game.id, seats=[mara.id], title="Salted oil", text=clue)
        await bench.table.write_note(game.id, mara.id, note)
        await bench.table.write_note(game.id, gm.id, "GM only: the bell tower is a trap.")
    assert await bench.step(game.id) == "seat"
    recorder = Recorder(jev(0.1))
    assert await bench.step(game.id) == "judge"

    (asked,) = recorder.asked
    assert set(asked.state) == CONTEXT_KEYS
    assert asked.state["speaker"] == "Mara" and asked.state["next"] == "Quinn"
    assert asked.state["queue"] == [{"kind": "speak", "seat": "Quinn"}]
    sent = json.dumps(asked.model_dump(mode="json"), ensure_ascii=False)
    brief = (await bench.games.game(game.id)).director_brief
    private = [whisper, clue, note, "bell tower", SECRET, SELF_NOTE, WORLD_FACT, "Oren"]
    assert [text for text in private if text in sent] == []
    assert not brief or brief not in sent
    assert quinn.name in sent


async def test_a_live_decision_model_is_metered_and_traced_under_the_channel_judge(bench, monkeypatch):
    calls: list[httpx.Request] = []

    def endpoint(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=jev(0.2, "table_dialogue", model="jev-1.14.0"))

    # The decision model goes over HTTP; text purposes stay on the offline test model.
    config = lane(0.5, slots=ModelDefaults(default="test:default"))
    sink = await _laned(bench, monkeypatch, config, transport=httpx.MockTransport(endpoint))
    game, seats = await _spoken(bench)
    TestProviderControl.register_responder(
        Purpose.channel_judge, lambda messages, seed: pytest.fail("the LLM judge was not expected to run")
    )
    assert await bench.step(game.id) == "judge"

    (sent,) = calls
    assert str(sent.url) == "https://api.typesafe.ai/v1/systemone"
    assert sent.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(sent.content)
    assert body["model"] == "jev-1.14.0" and set(body["state"]) == CONTEXT_KEYS
    floor, reason = body["questions"]["floor"], body["questions"]["reason"]
    assert list(floor["criteria"]) == ["gm_intervene", "continue_queue"]
    assert list(reason["criteria"]) == list(REASONS) and reason["criteria"] == REASONS

    trace = sink.decision()
    assert (trace.requested_model, trace.model, trace.requests) == (
        "typesafe:jev-1.14.0",
        "typesafe:jev-1.14.0",
        1,
    )
    assert (trace.tokens_in, trace.tokens_out, trace.cost_usd_micros) == (900, 0, 38)
    assert trace.messages_json is not None and json.loads(trace.messages_json)["state"] == body["state"]
    async with bench.env.read() as repos:
        (row,) = await repos.usage.list(UsageQuery(game_id=game.id, purpose=Purpose.channel_judge.value), limit=10)
    assert (row.provider, row.model, row.outcome) == ("typesafe", "typesafe:jev-1.14.0", "ok")
    assert (row.seat_id, row.trace_id, row.cost_usd_micros) == (seats["GM"].id, trace.id, 38)
    assert KEY not in (trace.messages_json or "")
