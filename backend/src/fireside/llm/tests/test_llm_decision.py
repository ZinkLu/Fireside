"""The decision route chosen at assembly, and the language model that answers a decision purpose through PydanticAI."""

from __future__ import annotations

import json

import httpx
import pytest
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError

from fireside.llm.config import (
    TEST_MODEL_ID,
    DecisionModelConfig,
    DecisionModelsConfig,
    LlmConfig,
    ModelConfig,
    ModelDefaults,
    ProviderConfig,
    RetryConfig,
)
from fireside.llm.decision import LLM_DECISION_INSTRUCTIONS, REASON_CHARS, llm_instructions
from fireside.llm.secrets import InMemorySecretsStore
from fireside.llm.testing import TestProviderControl
from fireside.models.ids import new_game_id, new_seat_id
from fireside.models.llm import CallContext, DecisionAnswer, DecisionQuestion, DecisionRequest, Purpose
from tests.support.jev import llm_floor

KEY = "ts-test-key-0003"
FAST = "test:fast"
MAIN = TEST_MODEL_ID
#: The state and the one floor question a judged turn asks, in the order the judge offers its options.
REQUEST = DecisionRequest(
    state={"speaker": "Mara", "turn": ["speech: I draw my blade on the ferryman."], "next": "Quinn"},
    questions={
        "floor": DecisionQuestion(
            instructions="speaker has just taken turn. Must the Game Master take the floor before next acts?",
            options={"gm_intervene": "Yes. The turn uses force.", "continue_queue": "No. The turn is table talk."},
        )
    },
)
SYSTEM_ONE_ANSWER = {
    "model": "jev-1.14.0",
    "answers": {
        "floor": {
            "type": "choice",
            "choice": "continue_queue",
            "confidence": 0.6,
            "probabilities": {"gm_intervene": 0.2, "continue_queue": 0.8},
        }
    },
    "usage": {"input_tokens": 512, "output_tokens": 0},
}


def ctx() -> CallContext:
    return CallContext(game_id=new_game_id(), seat_id=new_seat_id())


def config(
    *, lane: float | None = None, cheap: str | None = FAST, default: str | None = MAIN, **llm: object
) -> LlmConfig:
    """A text registry with a fast and a main model, and optionally the channel judge's decision-model block."""
    return LlmConfig(
        providers={"typesafe": ProviderConfig(kind="typesafe")} if lane is not None else {},
        models={FAST: ModelConfig(provider="test", model="fast")},
        slots=ModelDefaults(default=default or "", cheap=cheap or ""),
        decision_models=DecisionModelsConfig(
            channel_judge=DecisionModelConfig(provider="typesafe", model="jev-1.14.0", intervention_threshold=lane)
            if lane is not None
            else None
        ),
        retry=RetryConfig(jitter=0, max_retries=0),
        **llm,
    )


class SystemOne:
    """A TypeSafe endpoint answering every request with one fixed response."""

    def __init__(self, response: httpx.Response | None = None) -> None:
        self.response = response or httpx.Response(200, json=SYSTEM_ONE_ANSWER)
        self.requests: list[httpx.Request] = []
        self.transport = httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.response


@pytest.fixture
def answers():
    """Answer the channel judge's offline language-model calls in turn, and give back whatever responder was there."""
    purpose = Purpose.channel_judge.value
    previous = TestProviderControl.responder(purpose)
    seen: list[list] = []

    def install(*replies: str) -> list[list]:
        queue = list(replies)

        def respond(messages, seed):
            seen.append(list(messages))
            return queue.pop(0) if len(queue) > 1 else queue[0]

        TestProviderControl.register_responder(purpose, respond)
        return seen

    yield install
    if previous is None:
        TestProviderControl.unregister_responder(purpose)
    else:
        TestProviderControl.register_responder(purpose, previous)


def _text_calls() -> list[dict]:
    """The language-model calls made under the judge's purpose; a decision model's offline answers are not among them."""
    return [
        call
        for call in TestProviderControl.history()
        if call["purpose"] == Purpose.channel_judge.value and call["schema"] != "decision"
    ]


# ---------------------------------------------------------------- the route, chosen once at assembly


def test_jev_with_its_credential_is_chosen_first(make_gateway):
    gateway = make_gateway(config(lane=0.3), secrets=InMemorySecretsStore({"typesafe": KEY}))
    route = gateway.decision_route(Purpose.channel_judge)
    assert route is not None and route.decision_model is not None
    assert (route.source, route.model, route.threshold, route.scores) == (
        "decision_model",
        "typesafe:jev-1.14.0",
        0.3,
        "decision_model",
    )
    assert route.describe() == {
        "kind": "decision_model",
        "model": "typesafe:jev-1.14.0",
        "source": "decision_model",
        "reason": "llm.decision_models.channel_judge is configured and its typesafe credential is set",
    }


def test_jev_without_its_credential_gives_way_to_the_fast_model_and_keeps_its_threshold(make_gateway):
    route = make_gateway(config(lane=0.3)).decision_route(Purpose.channel_judge)
    assert route is not None and route.decision_model is None
    assert (route.source, route.model, route.threshold, route.scores) == (
        "llm.slots.cheap",
        FAST,
        0.3,
        "self_reported",
    )
    assert route.reason == (
        "llm.decision_models.channel_judge is configured but its typesafe credential is not set; the fast model, "
        "llm.slots.cheap"
    )


def test_an_omitted_cheap_slot_gives_the_judge_the_main_model(make_gateway):
    route = make_gateway(config(cheap=None)).decision_route(Purpose.channel_judge)
    assert route is not None
    assert (route.source, route.model, route.threshold) == ("llm.slots.default", MAIN, None)
    assert route.describe()["kind"] == "language_model"
    assert route.reason == (
        "no llm.decision_models.channel_judge is configured; the main model, llm.slots.default, as llm.slots.cheap "
        "is not set"
    )


def test_a_forced_model_and_the_test_model_follow_the_cheap_slot_resolution(make_gateway):
    forced = make_gateway(config(model=FAST, default=None, cheap=None)).decision_route(Purpose.channel_judge)
    assert forced is not None and (forced.source, forced.model) == ("llm.model", FAST)
    offline = make_gateway(config(model="test")).decision_route(Purpose.channel_judge)
    assert offline is not None and (offline.source, offline.model) == ("llm.model", TEST_MODEL_ID)
    # Under model: test a configured decision model answers offline, with no credential.
    jev = make_gateway(config(lane=0.3, model="test")).decision_route(Purpose.channel_judge)
    assert jev is not None and jev.source == "decision_model"
    assert jev.reason == "llm.decision_models.channel_judge is configured; model: test answers offline"


async def test_without_any_route_the_judge_has_nothing_to_ask(make_gateway):
    gateway = make_gateway(config(cheap=None, default=None))
    assert gateway.decision_route(Purpose.channel_judge) is None
    with pytest.raises(ValidationError) as missing:
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert missing.value.details["key"] == "llm.decision_models.channel_judge"
    assert _text_calls() == []


async def test_the_route_is_never_switched_after_assembly(make_gateway, answers):
    answers(llm_floor("continue_queue"))
    secrets = InMemorySecretsStore()
    gateway = make_gateway(config(lane=0.3), secrets=secrets, transport=SystemOne().transport)
    secrets.set("typesafe", KEY)  # A credential set later does not bring Jev in.
    result = await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert (result.model, result.scores) == (FAST, "self_reported")

    TestProviderControl.reset()
    keyed = InMemorySecretsStore({"typesafe": KEY})
    endpoint = SystemOne()
    jev = make_gateway(config(lane=0.3), secrets=keyed, transport=endpoint.transport)
    keyed.delete("typesafe")  # Nor does a credential removed later let the fast model in: the call fails visibly.
    with pytest.raises(ProviderError) as unavailable:
        await jev.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert unavailable.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE
    assert endpoint.requests == [] and _text_calls() == []


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (httpx.Response(503, json={"detail": {"error_type": "overloaded", "message": "busy"}}), None),
        (httpx.Response(400, json={"detail": {"error_type": "invalid_request", "message": "no"}}), None),
        (httpx.Response(200, json={"model": "jev-1.14.0", "usage": {}}), ErrorCode.E_MODEL_OUTPUT_INVALID),
    ],
    ids=["overloaded", "rejected", "malformed"],
)
async def test_a_failing_jev_is_never_answered_by_the_language_model(
    make_gateway, answers, usage_rows, env, response, code
):
    answers(llm_floor("continue_queue"))
    endpoint = SystemOne(response)
    gateway = make_gateway(
        config(lane=0.3), secrets=InMemorySecretsStore({"typesafe": KEY}), transport=endpoint.transport
    )
    with pytest.raises(ProviderError) as failed:
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    if code is not None:
        assert failed.value.code == code
    assert len(endpoint.requests) == 1 and _text_calls() == []
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert (row.provider, row.outcome) == ("typesafe", "failed")


# ---------------------------------------------------------------- the language model's structured answer


async def test_the_language_model_reads_the_same_state_and_question_and_reports_its_own_scores(
    make_gateway, answers, usage_rows, env
):
    seen = answers(llm_floor("gm_intervene", p_intervene=0.7, confidence=0.6, reason="Mara draws  steel."))
    gateway = make_gateway(config(lane=0.3))
    result = await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())

    assert (result.provider, result.model, result.requested_model, result.scores) == (
        "test",
        FAST,
        FAST,
        "self_reported",
    )
    assert result.answers == {
        "floor": DecisionAnswer(
            choice="gm_intervene",
            confidence=0.6,
            probabilities={"gm_intervene": 0.7, "continue_queue": 0.3},
            reason="Mara draws steel.",
        )
    }
    # One request: the questions and their criteria as instructions, the state, exactly, as the prompt.
    ((system, prompt),) = seen
    assert system.role == "system" and system.content.startswith(llm_instructions(REQUEST))
    assert llm_instructions(REQUEST).startswith(LLM_DECISION_INSTRUCTIONS)
    assert "Must the Game Master take the floor before next acts?" in system.content
    assert system.content.index("`gm_intervene`: Yes. The turn uses force.") < system.content.index(
        "`continue_queue`: No. The turn is table talk."
    )
    assert json.loads(prompt.content) == REQUEST.state
    (call,) = _text_calls()
    assert (call["model"], call["schema"], call["repair"]) == (FAST, "DecisionAnswers", False)
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert (row.provider, row.model, row.outcome) == ("test", FAST, "ok")
    assert row.tokens_in > 0


async def test_scores_the_language_model_leaves_out_stay_out(make_gateway, answers):
    answers(llm_floor("continue_queue", reason="They are planning."))
    result = await make_gateway(config()).decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    # Never derived from the choice: no probability of 0 or 1 is made up for it.
    assert result.answers["floor"] == DecisionAnswer(
        choice="continue_queue", confidence=None, probabilities={}, reason="They are planning."
    )


INVALID = {
    "an option not offered": json.dumps(
        {"floor": {"choice": "maybe", "probabilities": None, "confidence": None, "reason": "Unsure."}}
    ),
    "probabilities that do not sum to 1": json.dumps(
        {
            "floor": {
                "choice": "gm_intervene",
                "probabilities": {"gm_intervene": 0.7, "continue_queue": 0.7},
                "confidence": None,
                "reason": "Force.",
            }
        }
    ),
    "a choice its own scores do not favour": llm_floor("continue_queue", p_intervene=0.7),
    "a confidence above 1": llm_floor("gm_intervene", p_intervene=0.7, confidence=1.5),
    "a reason too long": llm_floor("gm_intervene", reason="x" * (REASON_CHARS + 1)),
    "a field not asked for": json.dumps(
        {"floor": {"choice": "gm_intervene", "probabilities": None, "confidence": None, "reason": "", "why": "x"}}
    ),
}


@pytest.mark.parametrize("invalid", list(INVALID.values()), ids=list(INVALID))
async def test_an_invalid_answer_is_repaired_once(make_gateway, answers, usage_rows, env, invalid):
    seen = answers(invalid, llm_floor("gm_intervene", p_intervene=0.8, confidence=0.5))
    result = await make_gateway(config()).decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert result.answers["floor"].probabilities == {"gm_intervene": 0.8, "continue_queue": 0.2}
    assert len(seen) == 2 and result.attempts == 2
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert row.outcome == "repaired"


async def test_an_answer_still_invalid_after_its_repair_fails(make_gateway, answers, usage_rows, env):
    seen = answers(INVALID["an option not offered"])
    with pytest.raises(ProviderError) as invalid:
        await make_gateway(config()).decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert invalid.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID and len(seen) == 2
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert (row.model, row.outcome) == (FAST, "failed")


async def test_without_a_responder_the_offline_model_picks_the_first_option_and_reports_no_scores(make_gateway):
    purpose = Purpose.channel_judge.value
    previous = TestProviderControl.responder(purpose)
    TestProviderControl.unregister_responder(purpose)
    try:
        result = await make_gateway(config(model="test")).decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    finally:
        if previous is not None:
            TestProviderControl.register_responder(purpose, previous)
    assert (result.model, result.scores) == (TEST_MODEL_ID, "self_reported")
    floor = result.answers["floor"]
    assert (floor.choice, floor.probabilities, floor.confidence) == ("gm_intervene", {}, None)


async def test_a_cancelled_language_model_call_is_metered_as_cancelled(make_gateway, answers, usage_rows, env):
    answers(llm_floor("continue_queue"))
    TestProviderControl.cancel_on_call(1)
    with pytest.raises(DomainError) as cancelled:
        await make_gateway(config()).decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert cancelled.value.code == ErrorCode.E_CANCELLED
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert row.outcome == "cancelled"


async def test_a_real_fast_model_answers_through_its_provider_and_is_metered_as_itself(make_gateway, usage_rows, env):
    """An OpenAI-compatible fast model, over a mock transport: one request, the output tool only, attributed to it."""
    bodies: list[dict] = []

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        (tool,) = body["tools"]
        arguments = json.loads(llm_floor("continue_queue", p_intervene=0.15, confidence=0.7))
        return httpx.Response(
            200,
            json={
                "id": "completion-1",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "fast-1",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call-1",
                                    "type": "function",
                                    "function": {"name": tool["function"]["name"], "arguments": json.dumps(arguments)},
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 640, "completion_tokens": 40, "total_tokens": 680},
            },
        )

    fast = "fast-cloud:fast-1"
    gateway = make_gateway(
        LlmConfig(
            providers={"fast-cloud": ProviderConfig(kind="openai_compatible", base_url="https://fast.example/v1")},
            models={
                fast: ModelConfig(
                    provider="fast-cloud", model="fast-1", tools=True, json_schema=False, price_in=100, price_out=400
                ),
                "fast-cloud:main-1": ModelConfig(provider="fast-cloud", model="main-1", tools=True, json_schema=False),
            },
            slots=ModelDefaults(default="fast-cloud:main-1", cheap=fast),
        ),
        secrets=InMemorySecretsStore({"fast-cloud": "dummy-fast-test-key"}),
        transport=httpx.MockTransport(handle),
    )
    result = await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())

    assert (result.provider, result.model, result.scores) == ("openai_compatible:fast-cloud", fast, "self_reported")
    assert result.answers["floor"].probabilities == {"gm_intervene": 0.15, "continue_queue": 0.85}
    ((body),) = bodies
    assert body["model"] == "fast-1"
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert json.loads(body["messages"][1]["content"]) == REQUEST.state
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert (row.provider, row.model, row.outcome, row.tokens_in, row.tokens_out) == (
        "openai_compatible:fast-cloud",
        fast,
        "ok",
        640,
        40,
    )
