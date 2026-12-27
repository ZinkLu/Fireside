"""The channel judge: one floor question through the route chosen at assembly (Jev, else a language model in its place),
a direct floor ruling, failures, its context, privacy and traces."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import httpx
import pytest
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llmkit.errors import ProviderRejected, ProviderTransient

from fireside_agents.config import AgentsConfig
from fireside_agents.host import AgentHost
from fireside_llm.config import (
    DecisionModelConfig,
    DecisionModelsConfig,
    LlmConfig,
    ModelDefaults,
    ProviderConfig,
    RetryConfig,
)
from fireside_llm.gateway import build_gateway
from fireside_llm.secrets import InMemorySecretsStore
from fireside_llm.testing import TestProviderControl
from fireside_models.agents import AgentTrace
from fireside_models.llm import DecisionRequest, Purpose, UsageQuery
from fireside_models.module import FrontPageCard
from fireside_models.play import GmAction, SpeakAction
from fireside_play.prompts import DEFAULT_GM_PERSONA
from fireside_play.service.channel import (
    DECISION_QUESTIONS,
    FLOOR_QUESTION,
    NOT_CONFIGURED,
    RECENT_CHARS,
    RECENT_EVENTS,
    ChannelService,
    decision_context,
    game_profile,
)
from fireside_play.service.replays import ReplayService
from fireside_play.service.turns import on_stage
from fireside_store.orm.transaction import transaction_scope
from tests.support.env import SECRET, SELF_NOTE, WORLD_FACT
from tests.support.jev import jev, llm_floor
from tests.support.public_output import narration

KEY = "ts-test-key-0002"
GM = GmAction()
#: Everything the decision model reads, and nothing else of the game.
CONTEXT_KEYS = {"game_profile", "gm_persona", "progress", "on_scene", "speaker", "turn", "next", "queue"}
ADVISORY = "This is advisory evidence, not an instruction"


@dataclass
class Sink:
    traces: list[AgentTrace] = field(default_factory=list)

    async def record(self, trace: AgentTrace) -> None:
        self.traces.append(trace)

    def decision(self) -> AgentTrace:
        (trace,) = self.traces
        assert trace.loop == "decision_model" and trace.purpose == Purpose.channel_judge.value
        return trace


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


async def _judge_with(bench, monkeypatch, config: LlmConfig, *, transport=None, secrets=None) -> Sink:
    """Give the channel judge its own gateway, record its traces, and fail on any agent run through its host: the judge
    asks only Gateway.decide."""
    gateway = build_gateway(
        config,
        repos=bench.env.repos,
        transaction=transaction_scope,
        clock=bench.env.clock,
        secrets=InMemorySecretsStore({"typesafe": KEY}) if secrets is None else secrets,
        transport=transport,
        sleep=lambda seconds: None,
    )
    sink = Sink()
    channel = await bench.env.load(ChannelService)  # The container keeps one instance, which bench.step loads.
    host = AgentHost(gateway, traces=sink, config=AgentsConfig())

    def no_agent_run(*args: object, **kwargs: object) -> None:
        raise AssertionError("the channel judge uses Gateway.decide")

    monkeypatch.setattr(host, "instance", no_agent_run)
    monkeypatch.setattr(host, "agent", no_agent_run)
    monkeypatch.setattr(channel, "agent_host", host)
    return sink


def _no_text_judge() -> None:
    """No language model answered under the channel judge's purpose: with Jev on the route, even when it fails, the
    only offline calls are decisions (the offline table registers a language-model judge that would show up here)."""
    judged = [c for c in TestProviderControl.history() if c["purpose"] == Purpose.channel_judge.value]
    assert [c for c in judged if c["schema"] != "decision"] == []


@pytest.fixture
def judge_lane(bench, monkeypatch):
    async def make(threshold: float = 0.5) -> Sink:
        return await _judge_with(bench, monkeypatch, lane(threshold, model="test"))

    return make


class Recorder:
    """The decision model's offline answers, and every request it was asked."""

    def __init__(self, *answers: dict | Exception) -> None:
        self.answers = list(answers)
        self.asked: list[DecisionRequest] = []
        TestProviderControl.register_decision_responder(Purpose.channel_judge.value, self.decide)

    def decide(self, request: DecisionRequest) -> dict:
        self.asked.append(request)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


async def _spoken(bench):
    """Open a table where Mara has spoken and Quinn waits: the judge owes a ruling on Mara's turn."""
    game = await bench.open()
    seats = await bench.seats(game.id)
    assert await bench.step(game.id) == "gm"
    assert await bench.step(game.id) == "seat"
    spoken = await bench.games.game(game.id)
    assert spoken.floor_queue == (SpeakAction(seat_id=seats["Quinn"].id), GM) and spoken.channel.unjudged_seq > 0
    return game, seats


def _spy_judgments(bench, monkeypatch) -> list[dict]:
    """Record every apply_judgment call with the floor as it stood when the call came: the only floor write."""
    table = bench.table
    original = table.apply_judgment
    calls: list[dict] = []

    async def spy(game_id, *, turn_seq, intervene, reason):
        before = await bench.games.game(game_id)
        calls.append({"intervene": intervene, "reason": reason, "floor": before.floor_queue, "channel": before.channel})
        return await original(game_id, turn_seq=turn_seq, intervene=intervene, reason=reason)

    monkeypatch.setattr(table, "apply_judgment", spy)
    return calls


def _gm_resumes(prompts: list[dict], speakers: list[str]):
    """An offline GM that records each beat's input and hands the floor back to `speakers`."""

    def gm(messages, seed):
        if messages[-1].content.startswith('{"beat"'):
            prompts.append(json.loads(messages[-1].content))
            return json.dumps({"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": speakers}})
        return narration("Wind moves through the passage.")

    return gm


# ---------------------------------------------------------------- the threshold and the direct ruling


@pytest.mark.parametrize("p_intervene", [0.2, 0.5])
async def test_at_or_below_the_threshold_the_queue_goes_on_and_no_text_model_runs(
    bench, judge_lane, monkeypatch, p_intervene
):
    sink = await judge_lane(0.5)
    game, seats = await _spoken(bench)
    calls = _spy_judgments(bench, monkeypatch)
    recorder = Recorder(jev(p_intervene))
    last_seq = (await bench.visible(game.id, None))[-1].seq
    assert await bench.step(game.id) == "judge"

    after = await bench.games.game(game.id)
    assert after.floor_queue == (SpeakAction(seat_id=seats["Quinn"].id), GM)
    assert (after.channel.unjudged_seq, after.channel.paused_queue, after.channel.judge_reason) == (0, (), "")
    assert len(recorder.asked) == 1 and [c["intervene"] for c in calls] == [False]
    event = (await bench.visible(game.id, None))[-1]
    assert event.seq == last_seq + 1 and event.visibility.kind == "gm_only"
    assert not on_stage(event)
    assert event.detail.mechanics["floor_judgment"] == {
        "decision": "continue_queue",
        "turn_seq": calls[0]["channel"].unjudged_seq,
        "waiting": [after.waiting[0].model_dump(mode="json")],
        "paused_queue": [],
    }
    replays = await bench.env.load(ReplayService)
    async with bench.env.read():
        owner = await replays.export(game.id)
        assert owner["events"][-1]["seq"] == event.seq
        for seat in seats.values():
            if seat.role != "gm":
                assert event.seq not in owner["seat_views"][seat.id]["event_seqs"]
                assert "floor_judgment" not in json.dumps(await replays.export(game.id, view="seat", seat_id=seat.id))
        assert "floor_judgment" not in json.dumps(await replays.export(game.id, view="public"))
    _no_text_judge()
    trace = sink.decision()
    assert trace.output is not None
    assert trace.output["escalated"] is False
    assert (trace.output["intervene_probability"], trace.output["threshold"]) == (p_intervene, 0.5)
    assert trace.output["floor"]["probabilities"] == {"gm_intervene": p_intervene, "continue_queue": 1 - p_intervene}
    assert trace.output["final"]["decision"] == "continue_queue" and trace.output["final"]["by"] == "decision_model"
    assert set(trace.output) == {
        "stage",
        "route",
        "scores",
        "floor",
        "intervene_probability",
        "threshold",
        "escalated",
        "final",
    }
    assert trace.output["scores"] == "decision_model"
    assert trace.output["route"] == {
        "kind": "decision_model",
        "model": "typesafe:jev-1.14.0",
        "source": "decision_model",
        "reason": "llm.decision_models.channel_judge is configured; model: test answers offline",
    }
    # The queue goes on to Quinn, who is next.
    assert await bench.step(game.id) == "seat"


async def test_above_the_threshold_the_gm_takes_the_floor_with_advisory_evidence(bench, judge_lane, monkeypatch):
    sink = await judge_lane(0.5)
    game, seats = await _spoken(bench)
    quinn = seats["Quinn"]
    calls = _spy_judgments(bench, monkeypatch)
    before = await bench.games.game(game.id)
    Recorder(jev(0.51, confidence=0.37))
    assert await bench.step(game.id) == "judge"

    held = await bench.games.game(game.id)
    assert held.floor_queue == (GM,)
    assert held.channel.paused_queue == (SpeakAction(seat_id=quinn.id),) and held.channel.unjudged_seq == 0
    event = (await bench.visible(game.id, None))[-1]
    assert event.detail.mechanics["floor_judgment"]["paused_queue"] == [
        SpeakAction(seat_id=quinn.id).model_dump(mode="json")
    ]
    reason = held.channel.judge_reason
    for part in (
        "A very lightweight decision model (test:default)",
        "P(gm_intervene) = 0.510",
        "confidence 0.370",
        "threshold 0.5",
        ADVISORY,
    ):
        assert part in reason
    # One write, through apply_judgment, made after the call returned: the floor stood untouched until then.
    (call,) = calls
    assert (call["intervene"], call["reason"]) == (True, reason)
    assert (call["floor"], call["channel"]) == (before.floor_queue, before.channel)
    _no_text_judge()
    trace = sink.decision()
    assert trace.output is not None and trace.outcome == "ok"
    assert trace.output["escalated"] is True
    assert trace.output["final"] == {"decision": "gm_intervene", "reason": reason, "by": "decision_model"}

    # The GM's next beat reads the parked queue and the evidence, decides, and gives the floor back.
    prompts: list[dict] = []
    TestProviderControl.register_responder(Purpose.gm_turn, _gm_resumes(prompts, ["Quinn"]))
    assert await bench.step(game.id) == "gm"
    assert (prompts[0]["paused_queue"], prompts[0]["judge_reason"]) == (["Quinn"], reason)
    resumed = await bench.games.game(game.id)
    assert resumed.floor_queue == (SpeakAction(seat_id=quinn.id), GM)
    assert (resumed.channel.paused_queue, resumed.channel.judge_reason) == ((), "")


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
async def test_a_failed_decision_model_hands_the_floor_to_the_gm_and_no_text_model_stands_in(
    bench, judge_lane, failure, error
):
    sink = await judge_lane(0.5)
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
    _no_text_judge()
    trace = sink.decision()
    assert trace.outcome == "failed" and trace.error is not None and trace.error.startswith(error)
    assert trace.output is not None
    assert trace.output["threshold"] == 0.5 and trace.output["floor"] is None
    assert trace.output["final"]["by"] == "failure"
    assert trace.requests == len(recorder.asked) and trace.requested_model == "test:default"

    # The GM takes the floor with the failure in view and gives it back; no turn is lost or repeated.
    prompts: list[dict] = []
    TestProviderControl.register_responder(Purpose.gm_turn, _gm_resumes(prompts, ["Quinn"]))
    assert await bench.step(game.id) == "gm"
    assert (prompts[0]["paused_queue"], prompts[0]["judge_reason"]) == (["Quinn"], held.channel.judge_reason)
    assert (await bench.games.game(game.id)).floor_queue == (SpeakAction(seat_id=quinn.id), GM)


async def test_with_nothing_to_judge_every_judged_turn_goes_to_the_gm(bench, monkeypatch):
    sink = await _judge_with(bench, monkeypatch, LlmConfig())  # No decision model, and no text model to stand in.
    game, seats = await _spoken(bench)
    recorder = Recorder(jev(0.1))
    assert await bench.step(game.id) == "judge"

    held = await bench.games.game(game.id)
    assert held.floor_queue == (GM,)
    assert (held.channel.paused_queue, held.channel.judge_reason) == (
        (SpeakAction(seat_id=seats["Quinn"].id),),
        NOT_CONFIGURED,
    )
    assert "No decision model or language model is configured" in NOT_CONFIGURED
    assert recorder.asked == []
    _no_text_judge()
    trace = sink.decision()
    assert trace.outcome == "failed" and trace.error is not None and trace.error.startswith("E_VALIDATION")
    assert trace.output is not None
    assert (trace.output["threshold"], trace.output["floor"], trace.output["final"]["by"]) == (None, None, "failure")
    assert trace.requests == 0 and trace.requested_model is None
    async with bench.env.read() as repos:
        assert await repos.usage.list(UsageQuery(game_id=game.id, purpose=Purpose.channel_judge.value), limit=5) == []


async def test_an_interrupted_ruling_leaves_the_turn_owed_and_the_retry_asks_the_same(bench, judge_lane):
    sink = await judge_lane(0.5)
    game, seats = await _spoken(bench)
    stop = DomainError(ErrorCode.E_INTERRUPTED, "The server stopped mid-ruling.")
    recorder = Recorder(stop, jev(0.1))
    before = await bench.games.game(game.id)
    with pytest.raises(DomainError) as stopped:
        await bench.step(game.id)
    assert stopped.value.code == ErrorCode.E_INTERRUPTED
    held = await bench.games.game(game.id)
    assert (held.floor_queue, held.channel) == (before.floor_queue, before.channel)
    assert sink.decision().outcome == "cancelled"
    assert sink.decision().output["final"] is None

    # The next step judges the same turn again in full, from the same context, then the queue goes on.
    sink.traces.clear()
    assert await bench.step(game.id) == "judge"
    assert recorder.asked[-1] == recorder.asked[0]
    after = await bench.games.game(game.id)
    assert after.floor_queue == (SpeakAction(seat_id=seats["Quinn"].id), GM) and after.channel.unjudged_seq == 0


async def test_a_ruling_on_a_turn_the_floor_moved_past_is_dropped(bench, judge_lane, monkeypatch):
    await judge_lane(0.5)
    game, seats = await _spoken(bench)
    channel = await bench.env.load(ChannelService)
    gateway = channel.agent_host.gateway
    decide = gateway.decide
    Recorder(jev(0.9))

    async def moved_on(purpose, request, *, ctx):
        result = await decide(purpose, request, ctx=ctx)
        # While the decision model answered, the floor moved on: the GM called on Mara again.
        async with channel.transaction():
            await bench.table.call_on(game.id, [seats["Mara"].id])
        return result

    monkeypatch.setattr(gateway, "decide", moved_on)
    assert await bench.step(game.id) == "judge"
    after = await bench.games.game(game.id)
    assert after.floor_queue == (SpeakAction(seat_id=seats["Mara"].id), GM)
    assert (after.channel.unjudged_seq, after.channel.paused_queue, after.channel.judge_reason) == (0, (), "")


# ---------------------------------------------------------------- what the decision model reads


async def test_the_decision_model_reads_only_the_public_projection(bench, judge_lane):
    await judge_lane(0.5)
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
    # Oren is seated but off scene: neither his name nor his card's secret reaches the decision model.
    private = [whisper, clue, note, "bell tower", "Salted oil", SECRET, SELF_NOTE, WORLD_FACT, "Oren", "ledger"]
    assert [text for text in private if text in sent] == []
    assert brief and brief not in sent and "Guardrails" not in sent
    assert quinn.name in sent


async def test_the_profile_and_persona_come_from_the_frozen_game(bench, judge_lane):
    await judge_lane(0.5)
    persona = "Terse and wry. Lets talk breathe; rules only when the dice must decide."
    async with bench.env.write():
        game = await bench.games.open(bench.seeded.version_id, gm_persona=persona)
    assert await bench.step(game.id) == "gm"
    assert await bench.step(game.id) == "seat"
    recorder = Recorder(jev(0.1))
    assert await bench.step(game.id) == "judge"
    content = (await bench.games.version(game)).content
    assert content.front_page_card is not None
    (asked,) = recorder.asked
    assert asked.state["game_profile"] == {
        "title": "The Midnight Letter",
        "description": content.front_page_card.description,
        "rules": "none: outcomes follow the fiction",
    }
    assert asked.state["gm_persona"] == persona

    # A game that chose no persona sends the default, the one its GM and Director use.
    plain, _ = await _spoken(bench)
    assert await bench.step(plain.id) == "judge"
    assert recorder.asked[-1].state["gm_persona"] == DEFAULT_GM_PERSONA


def test_the_public_profile_never_reads_the_gm_premise():
    from fireside_models.module import ModuleContent

    premise = "GM only: the abbot is the smuggler."
    carded = ModuleContent(
        title="The Pier",
        seed=premise,
        front_page_card=FrontPageCard(description="Fog over the pier.", cover_ref=None, stage_frame=None),
    )
    assert game_profile(carded, "Basic Rules") == {
        "title": "The Pier",
        "description": "Fog over the pier.",
        "rules": "Basic Rules",
    }
    # A version from before title pages showed its seed in the lobby, so only that public text is excerpted.
    legacy = ModuleContent(title="Old", seed="A quiet harbor town.\n\nMore lobby text.")
    assert game_profile(legacy, None)["description"] == "A quiet harbor town."


async def test_progress_follows_the_committed_turns_and_the_current_scene(bench, judge_lane):
    await judge_lane(0.5)
    game = await bench.open()
    seats = await bench.seats(game.id)
    mara, quinn, oren = seats["Mara"], seats["Quinn"], seats["Oren"]
    assert await bench.step(game.id) == "gm"
    async with bench.env.write():
        await bench.table.set_scene(game.id, title="The Bell Tower", time="Dusk", add_members=[oren.id])
        await bench.table.call_on(game.id, [mara.id, quinn.id, oren.id])
    recorder = Recorder(jev(0.1))
    TestProviderControl.register_responder(
        Purpose.seat_turn, lambda messages, seed: "<speech>Who rang the bell?</speech>"
    )
    assert await bench.step(game.id) == "seat"
    assert await bench.step(game.id) == "judge"
    first = recorder.asked[-1].state
    assert first["progress"]["scene"] == "The Bell Tower, Dusk"
    assert first["progress"]["recent"][-1] == "scene: The Bell Tower, Dusk"
    assert first["progress"]["recent"][0].startswith("GM narration: ")
    assert first["turn"] == ["speech: Who rang the bell?"]

    # Quinn's turn is judged next, and Mara's committed turn is now part of the progress before it.
    TestProviderControl.register_responder(Purpose.seat_turn, lambda messages, seed: "<speech>Not me.</speech>")
    assert await bench.step(game.id) == "seat"
    assert await bench.step(game.id) == "judge"
    second = recorder.asked[-1].state
    assert second["progress"]["recent"][-1] == "Mara speech: Who rang the bell?"
    assert (second["speaker"], second["turn"], second["next"]) == ("Quinn", ["speech: Not me."], "Oren")


async def test_progress_is_bounded_and_keeps_only_public_stage_events(bench):
    game, seats = await _spoken(bench)
    mara, gm = seats["Mara"], seats["GM"]
    long_text = "The tide climbs the stair. " * 40
    async with bench.env.write():
        for index in range(RECENT_EVENTS + 3):
            await bench.table.narrate(game.id, text=f"Beat {index}. {long_text}End {index}.")
        await bench.table.whisper(game.id, mara.id, "Only Mara hears this.", sender=gm.id)
    game = await bench.games.game(game.id)
    events = await bench.visible(game.id, gm.id)
    turn = [e for e in events if e.kind in ("speech", "action") and e.author_seat_id == mara.id]
    context = decision_context(game, list(seats.values()), turn, events, profile={})
    recent = context["progress"]["recent"]
    assert len(recent) == RECENT_EVENTS
    assert all(len(line) <= len("GM narration: ") + RECENT_CHARS for line in recent)
    # Each line keeps its latest part, and the latest events are the ones kept.
    assert recent[-1].endswith(f"End {RECENT_EVENTS + 2}.") and recent[0].endswith("End 3.")
    assert "Only Mara hears this." not in json.dumps(context)


# ---------------------------------------------------------------- the provider, metered and traced


async def test_a_live_decision_model_is_asked_one_question_and_is_metered_and_traced(bench, monkeypatch):
    calls: list[httpx.Request] = []

    def endpoint(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=jev(0.2, model="jev-1.14.0"))

    # The decision model goes over HTTP; text purposes stay on the offline test model.
    config = lane(0.5, slots=ModelDefaults(default="test:default"))
    sink = await _judge_with(bench, monkeypatch, config, transport=httpx.MockTransport(endpoint))
    game, seats = await _spoken(bench)
    assert await bench.step(game.id) == "judge"

    (sent,) = calls
    assert str(sent.url) == "https://api.typesafe.ai/v1/systemone"
    assert sent.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(sent.content)
    assert body["model"] == "jev-1.14.0" and set(body["state"]) == CONTEXT_KEYS
    (name,) = body["questions"]
    assert name == "floor" and list(body["questions"]["floor"]["criteria"]) == ["gm_intervene", "continue_queue"]
    for source in ("progress", "game_profile", "gm_persona"):
        assert source in body["questions"]["floor"]["instructions"]

    trace = sink.decision()
    assert (trace.requested_model, trace.model, trace.requests) == ("typesafe:jev-1.14.0", "typesafe:jev-1.14.0", 1)
    assert (trace.tokens_in, trace.tokens_out, trace.cost_usd_micros) == (900, 0, 38)
    assert trace.messages_json is not None and json.loads(trace.messages_json)["state"] == body["state"]
    async with bench.env.read() as repos:
        (row,) = await repos.usage.list(UsageQuery(game_id=game.id, purpose=Purpose.channel_judge.value), limit=10)
    assert (row.provider, row.model, row.outcome) == ("typesafe", "typesafe:jev-1.14.0", "ok")
    assert (row.seat_id, row.trace_id, row.cost_usd_micros) == (seats["GM"].id, trace.id, 38)
    assert KEY not in (trace.messages_json or "")


# ---------------------------------------------------------------- a language model in the decision model's place


class LlmJudge:
    """The channel judge's offline language model: its structured answers in turn, and every request it was sent."""

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.sent: list[list] = []
        TestProviderControl.register_responder(Purpose.channel_judge, self.answer)

    def answer(self, messages, seed) -> str:
        self.sent.append(list(messages))
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


def _fast_model(threshold: float | None = None) -> LlmConfig:
    """The offline test model as the fast model, not forced: with a decision-model block it lacks its credential."""
    slots = ModelDefaults(default="test:default", cheap="test:default")
    return lane(threshold, slots=slots) if threshold is not None else LlmConfig(slots=slots)


def _llm_calls() -> list[dict]:
    return [c for c in TestProviderControl.history() if c["purpose"] == Purpose.channel_judge.value]


async def test_without_a_decision_model_the_fast_model_judges_and_its_choice_decides(bench, monkeypatch):
    sink = await _judge_with(bench, monkeypatch, _fast_model(), secrets=InMemorySecretsStore())
    game, seats = await _spoken(bench)
    calls = _spy_judgments(bench, monkeypatch)
    # Its own P(gm_intervene) is 0.3, but no threshold is configured: none is invented, and its choice stands.
    judge = LlmJudge(llm_floor("continue_queue", p_intervene=0.3, confidence=0.6, reason="Mara asks Quinn."))
    assert await bench.step(game.id) == "judge"

    after = await bench.games.game(game.id)
    assert after.floor_queue == (SpeakAction(seat_id=seats["Quinn"].id), GM) and after.channel.unjudged_seq == 0
    assert [c["intervene"] for c in calls] == [False] and len(judge.sent) == 1
    trace = sink.decision()
    assert trace.output is not None and trace.outcome == "ok"
    assert trace.output["route"] == {
        "kind": "language_model",
        "model": "test:default",
        "source": "llm.slots.cheap",
        "reason": "no llm.decision_models.channel_judge is configured; the fast model, llm.slots.cheap",
    }
    assert (trace.output["scores"], trace.output["threshold"], trace.output["escalated"]) == (
        "self_reported",
        None,
        False,
    )
    assert trace.output["floor"] == {
        "choice": "continue_queue",
        "confidence": 0.6,
        "probabilities": {"gm_intervene": 0.3, "continue_queue": 0.7},
        "reason": "Mara asks Quinn.",
    }
    assert trace.output["final"]["by"] == "decision_model"
    assert "no threshold is configured, so its choice decides" in trace.output["final"]["reason"]
    assert (trace.requested_model, trace.model, trace.requests) == ("test:default", "test:default", 1)
    async with bench.env.read() as repos:
        (row,) = await repos.usage.list(UsageQuery(game_id=game.id, purpose=Purpose.channel_judge.value), limit=10)
    assert (row.provider, row.model, row.outcome, row.trace_id) == ("test", "test:default", "ok", trace.id)


@pytest.mark.parametrize(
    ("answer", "intervene", "evidence"),
    [
        (llm_floor("continue_queue", p_intervene=0.3, confidence=0.6), True, "self-reported P(gm_intervene) = 0.300"),
        (llm_floor("continue_queue", p_intervene=0.1), False, "threshold 0.1"),
        (llm_floor("gm_intervene"), True, "threshold 0.1, but it gave no probability, so its choice decides"),
    ],
    ids=["above", "equal", "no-probability"],
)
async def test_a_configured_threshold_holds_the_language_model_too(bench, monkeypatch, answer, intervene, evidence):
    # Jev is configured without its credential: the fast model judges, and Jev's threshold still applies.
    sink = await _judge_with(bench, monkeypatch, _fast_model(0.1), secrets=InMemorySecretsStore())
    game, seats = await _spoken(bench)
    calls = _spy_judgments(bench, monkeypatch)
    before = await bench.games.game(game.id)
    LlmJudge(answer)
    assert await bench.step(game.id) == "judge"

    trace = sink.decision()
    assert trace.output is not None and trace.output["route"]["source"] == "llm.slots.cheap"
    assert "credential is not set" in trace.output["route"]["reason"]
    assert (trace.output["threshold"], trace.output["escalated"]) == (0.1, intervene)
    (call,) = calls
    assert call["intervene"] is intervene and (call["floor"], call["channel"]) == (before.floor_queue, before.channel)
    assert evidence in trace.output["final"]["reason"]
    held = await bench.games.game(game.id)
    if not intervene:
        assert held.floor_queue == (SpeakAction(seat_id=seats["Quinn"].id), GM)
        return
    assert held.floor_queue == (GM,) and held.channel.paused_queue == (SpeakAction(seat_id=seats["Quinn"].id),)
    reason = held.channel.judge_reason
    for part in (
        "A language model (test:default), judging in place of a decision model, flagged this turn for the GM",
        evidence,
        "Its scores are self-assessed, not calibrated.",
        'Its note: "The turn speaks for itself."',
        ADVISORY,
    ):
        assert part in reason
    assert "very lightweight" not in reason
    # The GM's next beat reads the evidence as advisory and gives the floor back.
    prompts: list[dict] = []
    TestProviderControl.register_responder(Purpose.gm_turn, _gm_resumes(prompts, ["Quinn"]))
    assert await bench.step(game.id) == "gm"
    assert (prompts[0]["paused_queue"], prompts[0]["judge_reason"]) == (["Quinn"], reason)
    assert (await bench.games.game(game.id)).floor_queue == (SpeakAction(seat_id=seats["Quinn"].id), GM)


async def test_the_language_model_reads_exactly_the_public_projection(bench, monkeypatch):
    await _judge_with(bench, monkeypatch, _fast_model(), secrets=InMemorySecretsStore())
    game = await bench.open()
    seats = await bench.seats(game.id)
    mara, gm = seats["Mara"], seats["GM"]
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
    asked: list[DecisionRequest] = []
    channel = await bench.env.load(ChannelService)
    decide = channel.agent_host.gateway.decide

    async def spy(purpose, request, *, ctx):
        asked.append(request)
        return await decide(purpose, request, ctx=ctx)

    monkeypatch.setattr(channel.agent_host.gateway, "decide", spy)
    judge = LlmJudge(llm_floor("continue_queue"))
    assert await bench.step(game.id) == "judge"

    # The same request Jev would get: the one floor question, and the state as its prompt, exactly.
    (request,) = asked
    assert request.questions == DECISION_QUESTIONS and set(request.state) == CONTEXT_KEYS
    ((system, prompt),) = judge.sent
    assert json.loads(prompt.content) == request.state
    assert FLOOR_QUESTION.instructions in system.content
    sent = "\n".join(m.content for m in (system, prompt))
    brief = (await bench.games.game(game.id)).director_brief
    private = [whisper, clue, note, "bell tower", "Salted oil", SECRET, SELF_NOTE, WORLD_FACT, "Oren", "ledger"]
    assert [text for text in private if text in sent] == []
    assert brief and brief not in sent and "Guardrails" not in sent


async def test_a_failed_language_model_hands_the_floor_to_the_gm(bench, monkeypatch):
    sink = await _judge_with(bench, monkeypatch, _fast_model(0.1), secrets=InMemorySecretsStore())
    game, seats = await _spoken(bench)
    judge = LlmJudge(json.dumps({"floor": {"choice": "maybe"}}))
    assert await bench.step(game.id) == "judge"

    held = await bench.games.game(game.id)
    assert held.floor_queue == (GM,) and held.channel.paused_queue == (SpeakAction(seat_id=seats["Quinn"].id),)
    assert held.channel.judge_reason.startswith("The language model judging in place of a decision model failed (")
    assert len(judge.sent) == 2  # The answer and its one repair.
    trace = sink.decision()
    assert trace.outcome == "failed" and trace.error is not None and trace.error.startswith("E_MODEL_OUTPUT_INVALID")
    assert trace.output is not None and trace.output["final"]["by"] == "failure"
    assert trace.output["route"]["kind"] == "language_model" and trace.requested_model == "test:default"


async def test_an_interrupted_language_model_leaves_the_turn_owed(bench, monkeypatch):
    sink = await _judge_with(bench, monkeypatch, _fast_model(), secrets=InMemorySecretsStore())
    game, _ = await _spoken(bench)
    LlmJudge(llm_floor("continue_queue"))
    before = await bench.games.game(game.id)
    TestProviderControl.cancel_on_call(len(TestProviderControl.history()) + 1)
    with pytest.raises(DomainError) as cancelled:
        await bench.step(game.id)
    assert cancelled.value.code == ErrorCode.E_CANCELLED
    held = await bench.games.game(game.id)
    assert (held.floor_queue, held.channel) == (before.floor_queue, before.channel)
    assert sink.decision().outcome == "cancelled"
    assert [c["outcome"] for c in await _usage(bench, game.id)] == ["cancelled"]
    assert _llm_calls()


async def _usage(bench, game_id) -> list[dict]:
    async with bench.env.read() as repos:
        rows = await repos.usage.list(UsageQuery(game_id=game_id, purpose=Purpose.channel_judge.value), limit=10)
    return [{"outcome": row.outcome, "model": row.model} for row in rows]
