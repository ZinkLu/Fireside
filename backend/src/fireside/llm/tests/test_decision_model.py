"""The decision-model lane: TypeSafe's System One contract, typed answers, retries, failures and metering."""

from __future__ import annotations

import asyncio
import json
import math

import httpx
import pytest
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError
from fireside_llmkit import pool as pool_module

from fireside.llm.config import (
    DecisionModelConfig,
    DecisionModelsConfig,
    LlmConfig,
    ProviderConfig,
    RetryConfig,
)
from fireside.llm.decision import PROBABILITY_SUM_TOLERANCE, system_one_body
from fireside.llm.secrets import InMemorySecretsStore
from fireside.llm.testing import TestProviderControl
from fireside.models.ids import new_game_id, new_seat_id
from fireside.models.llm import CallContext, DecisionAnswer, DecisionQuestion, DecisionRequest, Purpose
from fireside_llmkit.errors import ProviderTransient

KEY = "ts-test-key-0001"
URL = "https://api.typesafe.ai/v1/systemone"
REQUEST = DecisionRequest(
    state={"speaker": "Mara", "turn": ["speech: Shall we ask the ferryman?"]},
    questions={
        "floor": DecisionQuestion(
            instructions="Must the Game Master step in?",
            options={"gm_intervene": "Yes.", "continue_queue": "No."},
        ),
    },
)


def lane_config(
    *,
    model: str = "jev-latest",
    threshold: float = 0.5,
    price_in: int | None = 42_000,
    timeout_s: float | None = None,
    max_retries: int = 3,
    **llm: object,
) -> LlmConfig:
    return LlmConfig(
        providers={"typesafe": ProviderConfig(kind="typesafe", timeout_s=timeout_s)},
        decision_models=DecisionModelsConfig(
            channel_judge=DecisionModelConfig(
                provider="typesafe", model=model, intervention_threshold=threshold, price_in=price_in
            )
        ),
        retry=RetryConfig(jitter=0, max_retries=max_retries),
        **llm,
    )


def answer(choice: str, probabilities: dict[str, float], confidence: float = 0.8) -> dict:
    return {"type": "choice", "choice": choice, "confidence": confidence, "probabilities": probabilities}


def body(
    *,
    model: str = "jev-1.14.0",
    floor: dict | None = None,
    usage: dict | None = None,
) -> dict:
    return {
        "model": model,
        "answers": {
            "floor": floor or answer("continue_queue", {"gm_intervene": 0.2, "continue_queue": 0.8}, 0.6),
        },
        "usage": usage if usage is not None else {"input_tokens": 512, "output_tokens": 0},
    }


class Endpoint:
    """A MockTransport System One endpoint that answers from a script and records every request."""

    def __init__(self, *responses: httpx.Response | dict) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        scripted = self.responses.pop(0) if self.responses else body()
        return scripted if isinstance(scripted, httpx.Response) else httpx.Response(200, json=scripted)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def ctx() -> CallContext:
    return CallContext(game_id=new_game_id(), seat_id=new_seat_id(), trace_id="atr_decision_trace")


async def test_the_request_follows_the_system_one_contract_and_the_answer_is_typed(make_gateway, env, usage_rows):
    endpoint = Endpoint()
    gateway = make_gateway(lane_config(), secrets=InMemorySecretsStore({"typesafe": KEY}), transport=endpoint.transport)
    call = ctx()
    result = await gateway.decide(Purpose.channel_judge, REQUEST, ctx=call)

    (sent,) = endpoint.requests
    assert (sent.method, str(sent.url)) == ("POST", URL)
    assert sent.headers["authorization"] == f"Bearer {KEY}"
    assert sent.headers["content-type"] == "application/json"
    # No optional feature header: TypeSafe documents none for System One, and nothing else may leak through.
    assert not [name for name in sent.headers if name.lower().startswith(("x-", "anthropic", "openai"))]
    sent_body = json.loads(sent.content)
    assert sent_body == system_one_body("jev-latest", REQUEST)
    assert sent_body == {
        "model": "jev-latest",
        "state": REQUEST.state,
        "questions": {
            "floor": {
                "type": "choice",
                "instructions": "Must the Game Master step in?",
                "criteria": {"gm_intervene": "Yes.", "continue_queue": "No."},
            },
        },
    }
    # Criteria keep the caller's option order, which is the order the model reads them in.
    assert list(sent_body["questions"]["floor"]["criteria"]) == ["gm_intervene", "continue_queue"]

    # The alias asked for and the versioned model that answered are both kept.
    assert (result.provider, result.requested_model, result.model) == (
        "typesafe",
        "typesafe:jev-latest",
        "typesafe:jev-1.14.0",
    )
    assert result.answers["floor"] == DecisionAnswer(
        choice="continue_queue", confidence=0.6, probabilities={"gm_intervene": 0.2, "continue_queue": 0.8}
    )
    assert set(result.answers) == {"floor"}
    assert result.attempts == 1
    # Input is priced per million tokens and output is free: 512 tokens at $0.042 per million is 22 micro-dollars.
    assert (result.usage.tokens_in, result.usage.tokens_out, result.usage.cost_usd_micros) == (512, 0, 22)
    assert not result.usage.cost_unknown

    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert (row.provider, row.model, row.outcome) == ("typesafe", "typesafe:jev-1.14.0", "ok")
    assert (row.tokens_in, row.tokens_out, row.cost_usd_micros) == (512, 0, 22)
    assert (row.game_id, row.seat_id, row.trace_id) == (call.game_id, call.seat_id, "atr_decision_trace")


async def test_the_key_comes_from_the_typesafe_environment_variable(make_gateway):
    endpoint = Endpoint()
    secrets = InMemorySecretsStore(env={"TYPESAFE_API_KEY": KEY})
    gateway = make_gateway(lane_config(), secrets=secrets, transport=endpoint.transport)
    await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert endpoint.requests[0].headers["authorization"] == f"Bearer {KEY}"


@pytest.mark.parametrize("synchronous", [False, True], ids=["async-transport", "sync-transport"])
async def test_rulings_reuse_the_client_and_gateway_shutdown_closes_it(make_gateway, monkeypatch, synchronous):
    endpoint = Endpoint()

    class SyncTransport(httpx.BaseTransport):
        def handle_request(self, request):
            return endpoint(request)

    transport = SyncTransport() if synchronous else endpoint.transport
    built = []
    original = pool_module.async_http_client

    def counting(timeout_s, transport=None):
        client = original(timeout_s, transport)
        built.append(client)
        return client

    monkeypatch.setattr(pool_module, "async_http_client", counting)
    secrets = InMemorySecretsStore({"typesafe": KEY})
    gateway = make_gateway(lane_config(timeout_s=12), secrets=secrets, transport=transport)
    try:
        for _ in range(3):
            result = await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
            assert result.answers["floor"].probabilities == {"gm_intervene": 0.2, "continue_queue": 0.8}
        assert len(built) == 1 and not built[0].is_closed
        assert built[0].timeout.read == 12
        assert [r.headers["authorization"] for r in endpoint.requests] == [f"Bearer {KEY}"] * 3

        # Credentials and transport are looked up for each ruling; replaced clients retire as for text providers.
        retired_after = []
        retire = gateway.models.http._retire

        def retire_now(pooled, *, after_s):
            retired_after.append(after_s)
            retire(pooled, after_s=0)

        monkeypatch.setattr(gateway.models.http, "_retire", retire_now)
        secrets.set("typesafe", "ts-replacement-key")
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
        assert len(built) == 2
        assert endpoint.requests[-1].headers["authorization"] == "Bearer ts-replacement-key"
        replacement = Endpoint()
        gateway.adapters.transport = replacement.transport
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
        assert len(built) == 3 and len(replacement.requests) == 1
        assert retired_after == [12, 12]
        for _ in range(20):
            if all(client.is_closed for client in built[:2]):
                break
            await asyncio.sleep(0.01)
        assert all(client.is_closed for client in built[:2]) and not built[2].is_closed
    finally:
        await gateway.aclose()
    assert all(client.is_closed for client in built)
    assert gateway.models.http.current("typesafe") is None


async def test_a_missing_key_fails_before_any_request(make_gateway, env, usage_rows):
    endpoint = Endpoint()
    secrets = InMemorySecretsStore({"typesafe": KEY})
    gateway = make_gateway(lane_config(), secrets=secrets, transport=endpoint.transport)
    # Without a key at assembly a language model would have been chosen; a key gone since then fails the call.
    secrets.delete("typesafe")
    with pytest.raises(ProviderError) as failed:
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert failed.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE
    assert failed.value.message == "Decision provider unavailable (typesafe)"
    assert failed.value.details["reason"] == "missing_key"
    assert failed.value.details["model"] == "typesafe:jev-latest"
    assert endpoint.requests == []
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert (row.outcome, row.model, row.tokens_in) == ("failed", "typesafe:jev-latest", 0)


async def test_an_unknown_price_is_recorded_as_unknown_cost(make_gateway, env, usage_rows):
    gateway = make_gateway(
        lane_config(price_in=None), secrets=InMemorySecretsStore({"typesafe": KEY}), transport=Endpoint().transport
    )
    result = await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert (result.usage.cost_usd_micros, result.usage.cost_unknown) == (0, True)
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert row.cost_unknown


def _with(path: tuple[str, ...], value: object) -> dict:
    """The default answer body with one field replaced, or removed when the value is ``...``."""
    payload = body()
    target = payload
    for key in path[:-1]:
        target = target[key]
    if value is ...:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return payload


MALFORMED = {
    "not an object": ["answers"],
    "no model": _with(("model",), ...),
    "blank model": _with(("model",), "  "),
    "a missing answer": _with(("answers", "floor"), ...),
    "an extra answer": _with(
        ("answers", "addressee"), answer("gm_intervene", {"gm_intervene": 1.0, "continue_queue": 0.0})
    ),
    "a text answer": _with(("answers", "floor", "type"), "text"),
    "a choice not offered": _with(("answers", "floor", "choice"), "maybe"),
    "a missing probability": _with(("answers", "floor", "probabilities"), {"continue_queue": 1.0}),
    "an extra probability": _with(
        ("answers", "floor", "probabilities"), {"gm_intervene": 0.2, "continue_queue": 0.8, "maybe": 0.0}
    ),
    "a probability above one": _with(
        ("answers", "floor", "probabilities"), {"gm_intervene": -0.2, "continue_queue": 1.2}
    ),
    "a string probability": _with(
        ("answers", "floor", "probabilities"), {"gm_intervene": "0.2", "continue_queue": 0.8}
    ),
    "a boolean probability": _with(("answers", "floor", "probabilities"), {"gm_intervene": False, "continue_queue": 1}),
    "probabilities that do not sum to one": _with(
        ("answers", "floor", "probabilities"),
        {"gm_intervene": 0.2, "continue_queue": 0.8 + 2 * PROBABILITY_SUM_TOLERANCE},
    ),
    "a choice that is not the most probable": _with(
        ("answers", "floor", "probabilities"), {"gm_intervene": 0.7, "continue_queue": 0.3}
    ),
    "no confidence": _with(("answers", "floor", "confidence"), ...),
    "a confidence above one": _with(("answers", "floor", "confidence"), 1.5),
    "no usage": _with(("usage",), ...),
    "negative usage": _with(("usage", "input_tokens"), -1),
    "fractional usage": _with(("usage", "input_tokens"), 1.5),
}


@pytest.mark.parametrize("case", list(MALFORMED))
async def test_a_malformed_answer_is_rejected_without_a_retry(case, make_gateway, env, usage_rows):
    endpoint = Endpoint(MALFORMED[case])
    gateway = make_gateway(lane_config(), secrets=InMemorySecretsStore({"typesafe": KEY}), transport=endpoint.transport)
    with pytest.raises(ProviderError) as failed:
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert failed.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID
    assert failed.value.details["attempts"] == 1 and failed.value.details["errors"]
    assert len(endpoint.requests) == 1 and gateway.sleeps == []
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert row.outcome == "failed"


@pytest.mark.parametrize("value", [math.nan, math.inf])
async def test_a_non_finite_score_is_rejected(value, make_gateway):
    raw = json.dumps(_with(("answers", "floor", "confidence"), value))  # Python's json writes NaN and Infinity.
    endpoint = Endpoint(httpx.Response(200, content=raw, headers={"content-type": "application/json"}))
    gateway = make_gateway(lane_config(), secrets=InMemorySecretsStore({"typesafe": KEY}), transport=endpoint.transport)
    with pytest.raises(ProviderError) as failed:
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert failed.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID


async def test_a_body_that_is_not_json_is_rejected(make_gateway):
    endpoint = Endpoint(httpx.Response(200, content=b"<html>gateway</html>"))
    gateway = make_gateway(lane_config(), secrets=InMemorySecretsStore({"typesafe": KEY}), transport=endpoint.transport)
    with pytest.raises(ProviderError) as failed:
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert failed.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID


async def test_rate_limits_and_overload_are_retried_with_the_gateway_policy(make_gateway, env, usage_rows):
    endpoint = Endpoint(
        httpx.Response(429, json={"error": "slow down"}, headers={"retry-after": "2"}),
        httpx.Response(529, json={"error": "overloaded"}),
        body(),
    )
    gateway = make_gateway(lane_config(), secrets=InMemorySecretsStore({"typesafe": KEY}), transport=endpoint.transport)
    result = await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert result.attempts == 3 and len(endpoint.requests) == 3
    # The 429 waits as long as Retry-After asks; the 529 takes the policy's second backoff step.
    assert gateway.sleeps == [2.0, 2.0]
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert row.outcome == "ok"


async def test_exhausted_retries_fail_with_the_last_status(make_gateway, env, usage_rows):
    endpoint = Endpoint(*(httpx.Response(529, json={"error": "overloaded"}) for _ in range(3)))
    gateway = make_gateway(
        lane_config(max_retries=2), secrets=InMemorySecretsStore({"typesafe": KEY}), transport=endpoint.transport
    )
    with pytest.raises(ProviderError) as failed:
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert failed.value.code == ErrorCode.E_PROVIDER_REJECTED
    assert failed.value.message == "Decision provider rejected the request (typesafe, 529)"
    assert (failed.value.details["status"], failed.value.details["attempts"]) == (529, 3)
    assert len(endpoint.requests) == 3
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert row.outcome == "failed"


@pytest.mark.parametrize(("status", "reason"), [(400, "request"), (401, "auth"), (413, "request"), (422, "request")])
async def test_rejections_are_not_retried(status, reason, make_gateway):
    # TypeSafe's error body, as its live API answers a wrong key.
    error = {"detail": {"error_type": "authentication_error", "message": "Check your API key."}}
    endpoint = Endpoint(httpx.Response(status, json=error))
    gateway = make_gateway(lane_config(), secrets=InMemorySecretsStore({"typesafe": KEY}), transport=endpoint.transport)
    with pytest.raises(ProviderError) as failed:
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert failed.value.code == ErrorCode.E_PROVIDER_REJECTED
    assert failed.value.message == "Decision provider rejected the request (typesafe): Check your API key."
    assert (failed.value.details["status"], failed.value.details["reason"]) == (status, reason)
    assert failed.value.details["attempts"] == 1
    assert len(endpoint.requests) == 1 and gateway.sleeps == []
    assert KEY not in failed.value.message and KEY not in repr(failed.value.details)


async def test_the_provider_timeout_bounds_the_whole_call(make_gateway, env, usage_rows):
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, json=body())

    gateway = make_gateway(
        lane_config(timeout_s=0.05),
        secrets=InMemorySecretsStore({"typesafe": KEY}),
        transport=httpx.MockTransport(slow),
    )
    with pytest.raises(ProviderError) as failed:
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert failed.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE
    assert failed.value.details["reason"] == "timeout"
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert row.outcome == "failed"


async def test_a_cancelled_call_is_metered_as_cancelled(make_gateway, env, usage_rows):
    endpoint = Endpoint()
    gateway = make_gateway(lane_config(), secrets=InMemorySecretsStore({"typesafe": KEY}), transport=endpoint.transport)

    def cancel() -> None:
        raise DomainError(ErrorCode.E_CANCELLED, "The table paused.")

    with pytest.raises(DomainError) as stopped:
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx().model_copy(update={"cancel_check": cancel}))
    assert stopped.value.code == ErrorCode.E_CANCELLED
    assert endpoint.requests == []
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert row.outcome == "cancelled"


async def test_only_a_configured_purpose_has_a_decision_model(make_gateway):
    gateway = make_gateway(LlmConfig())  # No decision model, and no text model to judge in its place.
    with pytest.raises(ValidationError) as missing:
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert missing.value.details["key"] == "llm.decision_models.channel_judge"
    laned = make_gateway(lane_config(), secrets=InMemorySecretsStore({"typesafe": KEY}), transport=Endpoint().transport)
    with pytest.raises(ValidationError):
        await laned.decide(Purpose.gm_turn, REQUEST, ctx=ctx())


async def test_a_forced_text_model_does_not_replace_the_decision_model(make_gateway):
    endpoint = Endpoint()
    gateway = make_gateway(lane_config(), secrets=InMemorySecretsStore({"typesafe": KEY}), transport=endpoint.transport)
    forced = ctx().model_copy(update={"model_override": "test:default"})
    result = await gateway.decide(Purpose.channel_judge, REQUEST, ctx=forced)
    assert result.model == "typesafe:jev-1.14.0" and len(endpoint.requests) == 1


async def test_test_mode_answers_offline_with_the_first_option(make_gateway, env, usage_rows):
    endpoint = Endpoint()
    gateway = make_gateway(
        lane_config(model="jev-1.14.0").model_copy(update={"model": "test"}), transport=endpoint.transport
    )
    result = await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert endpoint.requests == []
    assert (result.provider, result.model, result.requested_model) == ("test", "test:default", "test:default")
    assert result.answers["floor"] == DecisionAnswer(
        choice="gm_intervene", confidence=1.0, probabilities={"gm_intervene": 1.0, "continue_queue": 0.0}
    )
    assert result.usage.tokens_in > 0 and result.usage.cost_usd_micros == 0 and not result.usage.cost_unknown
    (row,) = await usage_rows(env, purpose=Purpose.channel_judge.value)
    assert (row.provider, row.model, row.outcome) == ("test", "test:default", "ok")


async def test_test_mode_uses_a_registered_responder_and_retries_its_transient_failures(make_gateway):
    gateway = make_gateway(lane_config().model_copy(update={"model": "test"}))
    asked: list[DecisionRequest] = []

    def respond(request: DecisionRequest) -> dict:
        asked.append(request)
        if len(asked) == 1:
            raise ProviderTransient("test", "busy", status=529)
        return body(model="default")

    TestProviderControl.register_decision_responder(Purpose.channel_judge.value, respond)
    result = await gateway.decide(Purpose.channel_judge, REQUEST, ctx=ctx())
    assert asked == [REQUEST, REQUEST] and result.attempts == 2
    assert result.answers["floor"].choice == "continue_queue"
    TestProviderControl.reset(clear_responders=True)
    assert TestProviderControl.decision_responder(Purpose.channel_judge.value) is None


async def test_an_offline_decision_is_one_call_of_the_test_provider_with_its_injected_faults(make_gateway):
    gateway = make_gateway(lane_config().model_copy(update={"model": "test"}))
    call = ctx()
    await gateway.decide(Purpose.channel_judge, REQUEST, ctx=call)
    (served,) = TestProviderControl.history()
    assert (served["purpose"], served["game_id"], served["seat_id"]) == ("channel_judge", call.game_id, call.seat_id)
    # Injected faults reach the decision lane as they reach a text call: a failure is retried, a malformed answer is
    # refused, and a cancellation propagates.
    TestProviderControl.fail_on_call(2, code="transient")
    assert (await gateway.decide(Purpose.channel_judge, REQUEST, ctx=call)).attempts == 2
    TestProviderControl.invalid_output_on_call(4)
    with pytest.raises(ProviderError) as invalid:
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=call)
    assert invalid.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID
    TestProviderControl.cancel_on_call(5)
    with pytest.raises(DomainError) as cancelled:
        await gateway.decide(Purpose.channel_judge, REQUEST, ctx=call)
    assert cancelled.value.code == ErrorCode.E_CANCELLED
    assert [c["purpose"] for c in TestProviderControl.history()] == ["channel_judge"] * 5
