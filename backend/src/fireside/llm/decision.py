"""The decision-model lane: typed decisions from a System One provider, retried and metered like model calls.

Only a purpose configured under ``llm.decision_models`` uses it. A decision model answers predefined Choice questions
with a choice, a probability for every option and a confidence; it writes no text, calls no tools and changes no state.
The caller decides what an answer means.

The TypeSafe adapter follows TypeSafe's published System One API (OpenAPI 0.2.0, docs.typesafe.ai): ``POST
/v1/systemone`` with a Bearer key, a ``state``, and named ``questions``, answered under the same names with the model
that answered and its token usage. Under ``model: test`` every request is answered offline and nothing leaves the
process.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

import httpx
from fireside_kernel.context import trace_id as trace_id_var
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError
from fireside_kernel.money import cost_from_tokens
from fireside_llmkit.errors import ProviderFailure, ProviderTransient, ProviderUnavailable
from fireside_llmkit.http import raise_for_status, transport_failure
from fireside_llmkit.retry import delay_for, pause, retry_schedule

from fireside.llm._pai import ensure_outside_write_transaction
from fireside.llm._providers.test import injected_failure
from fireside.llm.config import TEST_MODEL_ID, DecisionModelConfig
from fireside.llm.errors import to_domain_error
from fireside.llm.models.tokens import estimate_tokens
from fireside.llm.testing import TestProviderControl
from fireside.models.ids import new_usage_id
from fireside.models.llm import (
    CallContext,
    DecisionAnswer,
    DecisionQuestion,
    DecisionRequest,
    DecisionResult,
    Message,
    Outcome,
    Purpose,
    Usage,
    UsageRecord,
)

if TYPE_CHECKING:
    from fireside.llm.gateway import Gateway

logger = logging.getLogger(__name__)

SYSTEM_ONE_PATH = "/v1/systemone"
#: TypeSafe documents that an answer's probabilities "sum to approximately 1" without a bound; this is ours.
PROBABILITY_SUM_TOLERANCE = 0.05
#: The documented ``choice`` is the option with the highest probability; this absorbs float noise only.
_ARGMAX_TOLERANCE = 1e-6
_LABEL = "Decision provider"


class DecisionProvider(Protocol):
    """One decision-model provider: it returns the raw answer body, which the lane validates."""

    name: str

    async def answer(self, model: str, request: DecisionRequest, *, timeout_s: float) -> object: ...


class MalformedAnswer(Exception):
    """The provider's answer does not match the questions asked."""


def system_one_body(model: str, request: DecisionRequest) -> dict[str, Any]:
    """The System One request: every question is a Choice whose criteria are its options, in the order given."""
    return {
        "model": model,
        "state": request.state,
        "questions": {
            name: {"type": "choice", "instructions": question.instructions, "criteria": dict(question.options)}
            for name, question in request.questions.items()
        },
    }


class TypeSafeProvider:
    """TypeSafe's System One API. Requests carry JSON and the Bearer key only; no optional feature header is sent."""

    def __init__(
        self,
        name: str,
        base_url: str,
        key: Callable[[], str | None],
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.key = key
        self.transport = transport

    async def answer(self, model: str, request: DecisionRequest, *, timeout_s: float) -> object:
        key = self.key()
        if not key:
            raise ProviderUnavailable(self.name, "missing api key", reason="missing_key")
        body = system_one_body(model, request)
        headers = {"Authorization": f"Bearer {key}"}
        try:
            response = await self._post(body, headers, timeout_s)
        except httpx.HTTPError as exc:
            raise transport_failure(self.name, exc) from exc
        raise_for_status(response, self.name)
        try:
            return response.json()
        except ValueError as exc:
            raise MalformedAnswer("the response body is not JSON") from exc

    async def _post(self, body: dict[str, Any], headers: dict[str, str], timeout_s: float) -> httpx.Response:
        url = f"{self.base_url}{SYSTEM_ONE_PATH}"
        transport = self.transport
        if transport is None or isinstance(transport, httpx.AsyncBaseTransport):
            async with httpx.AsyncClient(timeout=timeout_s, transport=transport) as client:
                return await client.post(url, json=body, headers=headers)
        sync_transport = transport

        def send() -> httpx.Response:  # A synchronous test transport, as the gateway's other adapters accept.
            with httpx.Client(timeout=timeout_s, transport=sync_transport) as client:
                response = client.post(url, json=body, headers=headers)
                response.read()
                return response

        return await asyncio.to_thread(send)


class OfflineProvider:
    """Answers under ``model: test``: a registered responder, else each question's first option with certainty.

    Every answer counts as one call of the offline provider, in its history and its injected faults, as a text call
    does.
    """

    name = "test"

    def __init__(self, purpose: Purpose, ctx: CallContext | None = None) -> None:
        self.purpose = purpose
        self.ctx = ctx or CallContext()

    async def answer(self, model: str, request: DecisionRequest, *, timeout_s: float) -> object:
        TestProviderControl.check_allowed()
        n, fail_code, invalid, cancel, latency = TestProviderControl._next_call(
            {
                "purpose": self.purpose.value,
                "model": TEST_MODEL_ID,
                "seat_id": self.ctx.seat_id,
                "game_id": self.ctx.game_id,
                "repair": False,
                "schema": "decision",
            }
        )
        if latency:
            await asyncio.sleep(latency / 1000)
        if cancel:
            raise DomainError(ErrorCode.E_CANCELLED, "Call cancelled by the test provider", {"call": n})
        if fail_code:
            raise injected_failure(self.name, fail_code, n)
        if invalid:
            return {"model": model}
        responder = TestProviderControl.decision_responder(self.purpose.value)
        if responder is not None:
            return responder(request)
        return {
            "model": model,
            "answers": {name: _certain(question) for name, question in request.questions.items()},
            "usage": {
                "input_tokens": estimate_tokens(json.dumps(system_one_body(model, request), ensure_ascii=False)),
                "output_tokens": 0,
            },
        }


def _certain(question: DecisionQuestion) -> dict[str, Any]:
    first = next(iter(question.options))
    return {
        "type": "choice",
        "choice": first,
        "confidence": 1.0,
        "probabilities": {option: 1.0 if option == first else 0.0 for option in question.options},
    }


def _unit(value: object, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise MalformedAnswer(f"{path} is not a finite number")
    if not 0.0 <= value <= 1.0:
        raise MalformedAnswer(f"{path} is {value}, outside [0, 1]")
    return float(value)


def _count(value: object, path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise MalformedAnswer(f"{path} is not a non-negative integer")
    return value


def _choice(raw: object, question: DecisionQuestion, path: str) -> DecisionAnswer:
    if not isinstance(raw, dict) or raw.get("type") != "choice":
        raise MalformedAnswer(f"{path} is not a choice answer")
    choice = raw.get("choice")
    if not isinstance(choice, str) or choice not in question.options:
        raise MalformedAnswer(f"{path}.choice {choice!r} is not one of the offered options")
    raw_probabilities = raw.get("probabilities")
    if not isinstance(raw_probabilities, dict) or set(raw_probabilities) != set(question.options):
        raise MalformedAnswer(f"{path}.probabilities must name exactly the offered options")
    probabilities = {
        option: _unit(raw_probabilities[option], f"{path}.probabilities.{option}") for option in question.options
    }
    total = sum(probabilities.values())
    if abs(total - 1.0) > PROBABILITY_SUM_TOLERANCE:
        raise MalformedAnswer(f"{path}.probabilities sum to {total:.4f}, not 1")
    if probabilities[choice] + _ARGMAX_TOLERANCE < max(probabilities.values()):
        raise MalformedAnswer(f"{path}.choice {choice!r} is not the most probable option")
    confidence = _unit(raw.get("confidence"), f"{path}.confidence")
    return DecisionAnswer(choice=choice, confidence=confidence, probabilities=probabilities)


def parse_answer(payload: object, request: DecisionRequest) -> tuple[str, dict[str, DecisionAnswer], int, int]:
    """Validate a System One answer against the questions asked: (model, answers, input tokens, output tokens)."""
    if not isinstance(payload, dict):
        raise MalformedAnswer("the response is not a JSON object")
    model = payload.get("model")
    if not isinstance(model, str) or not model.strip():
        raise MalformedAnswer("model is missing")
    answers = payload.get("answers")
    if not isinstance(answers, dict) or set(answers) != set(request.questions):
        raise MalformedAnswer(f"answers must name exactly the questions asked: {sorted(request.questions)}")
    parsed = {name: _choice(answers[name], question, f"answers.{name}") for name, question in request.questions.items()}
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        raise MalformedAnswer("usage is missing")
    return (
        model.strip(),
        parsed,
        _count(usage.get("input_tokens"), "usage.input_tokens"),
        _count(usage.get("output_tokens"), "usage.output_tokens"),
    )


def _provider(gateway: Gateway, purpose: Purpose, lane: DecisionModelConfig, ctx: CallContext) -> DecisionProvider:
    if gateway.config.test_mode:
        return OfflineProvider(purpose, ctx)
    # Configuration admits only decision kinds here, and TypeSafe is the one there is.
    endpoint = gateway.config.providers[lane.provider].endpoint(lane.provider, gateway.config.timeout_s)
    return TypeSafeProvider(
        lane.provider,
        endpoint.base_url,
        lambda: gateway.secrets.get(lane.provider),
        transport=gateway.adapters.transport,
    )


@dataclass
class _Call:
    """One metered decision call: what it asked, of whom, and what came back."""

    purpose: Purpose
    provider: DecisionProvider
    model: str
    requested: str
    timeout_s: float
    offline: bool
    price_in: int | None
    attempts: int = 0
    payload: object = None
    reported: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    outcome: Outcome = "failed"
    started: float = field(default_factory=time.monotonic)

    def failed(self, failure: ProviderFailure) -> ProviderError:
        return to_domain_error(
            failure, model=self.requested, label=_LABEL, purpose=self.purpose.value, attempts=self.attempts
        )

    def invalid(self, exc: MalformedAnswer) -> ProviderError:
        logger.warning("decision answer for %s rejected: %s", self.purpose.value, exc)
        return ProviderError(
            ErrorCode.E_MODEL_OUTPUT_INVALID,
            "The decision model's answer did not match the questions asked",
            provider=self.provider.name,
            model=self.requested,
            purpose=self.purpose.value,
            errors=[str(exc)],
            attempts=self.attempts,
        )


async def _ask(gateway: Gateway, call: _Call, request: DecisionRequest, ctx: CallContext) -> object:
    """Send the request, retrying transient failures with the gateway's policy; the caller bounds the time."""
    schedule = retry_schedule(gateway.retry_policy, gateway.rng)
    while True:
        if ctx.cancel_check is not None:
            ctx.cancel_check()
        call.attempts += 1
        try:
            async with gateway.limiter.slot(call.provider.name):
                return await call.provider.answer(call.model, request, timeout_s=call.timeout_s)
        except ProviderTransient as failure:
            scheduled = next(schedule, None)
            if scheduled is None:
                logger.warning("decision provider gave up after %d attempts: %s", call.attempts, failure)
                raise
            delay = delay_for(gateway.retry_policy, scheduled, failure.retry_after_s)
            logger.warning("decision provider transient failure (%s); retry in %.2fs", failure, delay)
            await pause(gateway.sleep, delay)


async def _meter(gateway: Gateway, call: _Call, request: DecisionRequest, ctx: CallContext) -> Usage:
    """Record the call in the usage ledger under its purpose, whatever its outcome."""
    latency_ms = int((time.monotonic() - call.started) * 1000)
    model = call.reported or call.requested
    cost = 0 if call.offline else cost_from_tokens(call.tokens_in, call.price_in)
    usage = Usage(
        tokens_in=call.tokens_in,
        tokens_out=call.tokens_out,
        cost_usd_micros=cost,
        model=model,
        latency_ms=latency_ms,
        cost_unknown=not call.offline and call.price_in is None,
    )
    record = UsageRecord(
        id=new_usage_id(),
        ts=gateway.clock.now(),
        purpose=call.purpose,
        provider=call.provider.name,
        model=model,
        outcome=call.outcome,
        tokens_in=call.tokens_in,
        tokens_out=call.tokens_out,
        cost_usd_micros=cost,
        cost_unknown=usage.cost_unknown,
        latency_ms=latency_ms,
        world_id=ctx.world_id,
        game_id=ctx.game_id,
        seat_id=ctx.seat_id,
        job_id=ctx.job_id,
        trace_id=ctx.trace_id or trace_id_var.get(),
    )
    await gateway.ledger.safe_record(record)
    if gateway.config.keep_prompts:
        sent = [Message(role="user", content=json.dumps(system_one_body(call.model, request), ensure_ascii=False))]
        answered = [json.dumps(call.payload, ensure_ascii=False, default=str)] if call.payload is not None else []
        await asyncio.to_thread(gateway._keep_prompt, record, sent, answered)
    logger.info(
        "decision call done purpose=%s model=%s outcome=%s attempts=%d tokens=%d/%d",
        call.purpose.value,
        model,
        call.outcome,
        call.attempts,
        call.tokens_in,
        call.tokens_out,
    )
    return usage


async def decide(gateway: Gateway, purpose: Purpose, request: DecisionRequest, ctx: CallContext) -> DecisionResult:
    """Ask the purpose's decision model, retrying transient failures within one deadline, and meter the call.

    Raises a ``ProviderError`` when the provider is unavailable, rejects the request, runs out of retries or time, or
    answers in a shape that does not match the questions; nothing else is tried in its place.
    """
    lane = gateway.config.decision_model(purpose)
    if lane is None:
        raise ValidationError(
            f"No decision model is configured for {purpose.value}", {"key": f"llm.decision_models.{purpose.value}"}
        )
    ensure_outside_write_transaction(purpose.value)
    offline = gateway.config.test_mode
    endpoint_timeout = None if offline else gateway.config.providers[lane.provider].timeout_s
    call = _Call(
        purpose=purpose,
        provider=_provider(gateway, purpose, lane, ctx),
        model="default" if offline else lane.model,
        requested=TEST_MODEL_ID if offline else lane.model_id,
        timeout_s=endpoint_timeout if endpoint_timeout is not None else gateway.config.timeout_s,
        offline=offline,
        price_in=lane.price_in,
    )
    logger.info(
        "decision call purpose=%s model=%s game=%s seat=%s", purpose.value, call.requested, ctx.game_id, ctx.seat_id
    )
    deadline = asyncio.timeout(call.timeout_s)
    try:
        try:
            async with deadline:
                call.payload = await _ask(gateway, call, request, ctx)
        except TimeoutError as exc:
            if not deadline.expired():
                raise
            raise call.failed(
                ProviderTransient(call.provider.name, "decision timeout exceeded", kind="timeout")
            ) from exc
        except ProviderFailure as exc:
            raise call.failed(exc) from exc
        name, answers, call.tokens_in, call.tokens_out = parse_answer(call.payload, request)
        call.reported = f"{call.provider.name}:{name}"
        call.outcome = "ok"
    except MalformedAnswer as exc:
        raise call.invalid(exc) from exc
    except BaseException as exc:
        if (isinstance(exc, DomainError) and exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED)) or not (
            isinstance(exc, Exception)
        ):
            call.outcome = "cancelled"
        raise
    finally:
        usage = await _meter(gateway, call, request, ctx)
    return DecisionResult(
        provider=call.provider.name,
        model=call.reported,
        requested_model=call.requested,
        answers=answers,
        usage=usage,
        attempts=call.attempts,
    )


__all__ = [
    "PROBABILITY_SUM_TOLERANCE",
    "SYSTEM_ONE_PATH",
    "DecisionProvider",
    "MalformedAnswer",
    "OfflineProvider",
    "TypeSafeProvider",
    "decide",
    "parse_answer",
    "system_one_body",
]
