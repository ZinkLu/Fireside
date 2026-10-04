"""离线、确定性的 ``test`` 提供方（02-llm.md §4.8）。

- 无 schema：按用途从内置脚本中选一条，索引 = ``sha256(消息全文) % len``；
- 有 schema：schema 驱动的通用生成器产出合法实例，字符串字段按字段名取脚本文本（同样由哈希决定）；
- 回放模式优先（按 ``(purpose, seat_id, run 内序号)`` 查表），找不到回退到脚本；
- 故障注入见 ``fireside_llm.testing.TestProviderControl``；
- 用量按字符估算，价格 0。
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from functools import lru_cache
from importlib import resources
from typing import Any

from fireside_kernel.errors import DomainError, ErrorCode

from fireside_llm._providers.base import CompletionRequest, CompletionResult, EmbeddingResult
from fireside_llm.errors import ProviderRejected, ProviderTransient, ProviderUnavailable
from fireside_llm.models.spec import Availability, ModelSpec
from fireside_llm.models.tokens import estimate_messages_tokens, estimate_tokens
from fireside_llm.schema_gen import generate_instance
from fireside_llm.testing import TestProviderControl

logger = logging.getLogger(__name__)

INVALID_OUTPUT = "（这不是 JSON）{"
EMBED_DIM = 32

_FIELD_POOLS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("speech", "line", "dialog", "utter", "say", "quote"), "speech"),
    (("action", "gesture", "behavior", "behaviour"), "action"),
    (("narrat", "scene", "description", "describe"), "@narrator"),
    (("summary", "recap", "synopsis"), "@summary"),
    (("instruct", "direction", "guidance", "note_to"), "@director_instruct"),
    (("monologue", "thought", "inner", "belief"), "@monologue"),
    (("reason", "rationale", "explanation", "why", "evidence"), "reason"),
    (("title", "name", "label", "headline"), "title"),
    (("statement", "fact", "claim"), "statement"),
    (("prompt",), "@media_prompt"),
    (("text", "content", "body", "output", "result", "prose", "message"), "@self"),
)


@lru_cache(maxsize=1)
def _scripts() -> dict[str, Any]:
    raw = (resources.files("fireside_llm._providers") / "test_scripts.json").read_text(encoding="utf-8")
    return json.loads(raw)


def digest(messages: Sequence[Any]) -> int:
    h = hashlib.sha256()
    for m in messages:
        h.update(m.role.encode())
        h.update(b"\x00")
        h.update(m.content.encode("utf-8"))
        h.update(b"\x01")
    return int.from_bytes(h.digest()[:8], "big")


def scripted_text(purpose: str, seed: int) -> str:
    pool = _scripts()["purposes"].get(purpose)
    if not pool:
        logger.warning("test provider has no script for purpose %s; using generic text", purpose)
        pool = _scripts()["fields"]["short"]
    return pool[seed % len(pool)]


def _field_text(purpose: str, seed: int, field: str, index: int) -> str:
    name = field.lower()
    fields = _scripts()["fields"]
    for needles, pool_name in _FIELD_POOLS:
        if any(n in name for n in needles):
            if pool_name == "@self":
                return scripted_text(purpose, seed + index)
            if pool_name.startswith("@"):
                return scripted_text(pool_name[1:], seed + index)
            pool = fields[pool_name]
            return pool[(seed + index) % len(pool)]
    pool = fields["short"]
    return pool[(seed + index) % len(pool)]


class TestAdapter:
    __test__ = False
    name = "test"

    def complete(self, req: CompletionRequest) -> CompletionResult:
        TestProviderControl.check_allowed()
        purpose = req.purpose.value
        n, fail_code, invalid, cancel, latency = TestProviderControl._next_call(
            {
                "purpose": purpose,
                "model": req.spec.id,
                "seat_id": req.ctx.seat_id,
                "run_id": req.ctx.run_id,
                "repair": req.repair,
                "schema": req.schema_name,
            }
        )
        logger.debug("test provider call #%d purpose=%s schema=%s repair=%s", n, purpose, req.schema_name, req.repair)
        if latency:
            time.sleep(latency / 1000)
        if cancel:
            raise DomainError(ErrorCode.E_CANCELLED, "调用已取消（测试注入）", {"call": n})
        if fail_code:
            self._raise(fail_code, n)
        tokens_in = estimate_messages_tokens(req.messages)
        if invalid:
            logger.info("test provider returning invalid output on call #%d", n)
            return CompletionResult(
                text=INVALID_OUTPUT,
                tokens_in=tokens_in,
                tokens_out=estimate_tokens(INVALID_OUTPUT),
                model=req.spec.id,
                finish_reason="injected_invalid",
            )
        text = self._output(req)
        return CompletionResult(
            text=text, tokens_in=tokens_in, tokens_out=estimate_tokens(text), model=req.spec.id, finish_reason="stop"
        )

    def _raise(self, code: str, n: int) -> None:
        logger.info("test provider injecting failure %s on call #%d", code, n)
        if code == "transient":
            raise ProviderTransient(self.name, "injected transient failure", status=503)
        if code == "rejected":
            raise ProviderRejected(self.name, "injected rejection", status=400)
        if code == "content_policy":
            raise ProviderRejected(self.name, "injected content_policy rejection", status=400, reason="content_policy")
        raise ProviderUnavailable(self.name, "injected unavailability", reason="unreachable")

    def _output(self, req: CompletionRequest) -> str:
        purpose = req.purpose.value
        hit, replayed = TestProviderControl.replay_lookup(purpose, req.ctx.seat_id, req.ctx.run_id)
        if hit:
            text = replayed if isinstance(replayed, str) else json.dumps(replayed, ensure_ascii=False)
            logger.debug("test provider replay hit for %s", purpose)
            return text
        seed = digest(req.messages)
        responder = TestProviderControl.responder(purpose)
        if responder is not None:
            logger.debug("test provider responder hit for %s", purpose)
            return responder(req.messages, seed)
        if req.output_model is None:
            return scripted_text(purpose, seed)
        instance = generate_instance(req.output_model, lambda field, i: _field_text(purpose, seed, field, i))
        return instance.model_dump_json(by_alias=True)

    def embed(self, spec: ModelSpec, texts: Sequence[str], *, timeout_s: float) -> EmbeddingResult:
        TestProviderControl.check_allowed()
        fail, latency = TestProviderControl._next_embed()
        if latency:
            time.sleep(latency / 1000)
        if fail:
            self._raise(fail, -1)
        vectors = [embed_vector(t) for t in texts]
        return EmbeddingResult(vectors=vectors, tokens_in=sum(estimate_tokens(t) for t in texts))

    def ping(self) -> Availability:
        return Availability(ok=True, latency_ms=0, detail="ok", checked_at=datetime.now(UTC))

    def list_models(self) -> list[ModelSpec]:
        return []

    def close(self) -> None:
        return None


def embed_vector(text: str, dim: int = EMBED_DIM) -> list[float]:
    """确定性单位向量：sha256 展开。"""
    out: list[float] = []
    counter = 0
    while len(out) < dim:
        block = hashlib.sha256(f"{counter}:{text}".encode()).digest()
        out.extend((b - 127.5) / 127.5 for b in block)
        counter += 1
    vec = out[:dim]
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]
