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
        if purpose in ("authoring_chat", "authoring_generate"):
            return _authoring_output(req, seed)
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


def _authoring_output(req: CompletionRequest, seed: int) -> str:
    """离线创作模型读取真实世界上下文，返回可审阅且可应用的确定性输出。"""
    # The test provider accepts the gateway's open JSON payload; never imports an application package.
    payload = _authoring_payload(req)
    sources = payload.get("sources", [])
    citation_ids = [source["id"] for source in sources[:4]]
    if req.purpose.value == "authoring_chat":
        excerpts = [
            str(source.get("label", "")) + "：" + str(source.get("excerpt", ""))[:500] for source in sources[:4]
        ]
        answer = "当前 Base Wiki 中的资料：\n" + "\n".join(excerpts)
        if not sources or (len(sources) == 1 and not sources[0].get("excerpt", "")):
            answer = "当前世界还没有词条或基础设定。可以先创建人物、地点或一条世界规则。"
        return json.dumps({"answer": answer, "operations": [], "citation_ids": citation_ids}, ensure_ascii=False)
    prompt = str(payload.get("prompt", ""))
    selected = str(payload.get("selected_text", "")).strip()
    entity_id = payload.get("entity_id")
    kind = payload.get("kind") or "concept"
    if not entity_id and not selected and "世界基础框架" in prompt:
        return _authoring_framework(payload, sources, seed, citation_ids)
    label = selected[:100] or (
        str(payload.get("world_name", "世界"))
        + "·"
        + {
            "character": "巡行者",
            "place": "边境驿站",
            "item": "星图碎片",
            "faction": "档案议会",
            "concept": "记忆契约",
        }.get(kind, "设定")
        + f" {seed % 10000:04}"
    )
    summary = f"{label}与现有世界的历史和规则相关。它为居民提供信息交换与合作的机会，也带来资源分配的分歧。"
    if prompt:
        summary += "\n创作要求：" + prompt[:600]
    if entity_id:
        operation = {"action": "update_entity", "entity_id": entity_id, "summary": summary}
    else:
        operation = {"action": "create_entity", "kind": kind, "name": label, "summary": summary}
        if kind == "character":
            operation["profile"] = {
                "persona": "谨慎，重视承诺",
                "voice": "说话简洁，先确认事实",
                "motivation": "寻找失散同伴并保护自己的记录",
                "initial_beliefs": [],
                "play_notes": "遇到新的证据时愿意调整判断",
            }
    return json.dumps(
        {
            "answer": "已生成待审阅的词条草稿。离线测试模型的内容仅供功能验证。",
            "operations": [operation],
            "citation_ids": citation_ids,
        },
        ensure_ascii=False,
    )


def _authoring_framework(
    payload: dict[str, Any], sources: list[dict[str, Any]], seed: int, citation_ids: list[str]
) -> str:
    """确定性 Base Wiki 框架；JSON 是测试提供方的开放线协议。"""
    world_name = str(payload.get("world_name", "世界"))
    place = f"边境档案站 {seed % 10000:04}"
    faction = f"行路人议会 {seed % 10000:04}"
    previous = next((str(source.get("excerpt", "")) for source in sources if source.get("kind") == "world"), "")
    operations = [
        {
            "action": "update_world",
            "description": previous
            + "\n"
            + world_name
            + "的居民依靠跨地区传递的档案维持合作。旧记录与新证据发生冲突时，各地必须共同核验。",
        },
        {
            "action": "create_entity",
            "kind": "place",
            "name": place,
            "summary": "设在交通交汇处的公共档案站，保存各地通行记录，也为旅人提供短期庇护。",
        },
        {
            "action": "create_entity",
            "kind": "faction",
            "name": faction,
            "summary": "由各地代表组成，负责核对档案与调解边境通行争议；成员对公开记录的范围存在分歧。",
        },
        {
            "action": "create_fact",
            "statement": faction + "共同管理" + place + "。",
            "subject": faction,
            "predicate": "owns",
            "object": place,
        },
        {"action": "create_fact", "statement": "公共档案的修改必须留下旧版本，并由来自两个不同地区的见证人签署。"},
    ]
    return json.dumps(
        {
            "answer": "已生成世界简介、地点、组织、关系和核心规则，等待审阅。离线测试模型仅供功能验证。",
            "operations": operations,
            "citation_ids": citation_ids,
        },
        ensure_ascii=False,
    )


def _authoring_payload(req: CompletionRequest) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for message in reversed(req.messages):
        if message.role == "user":
            try:
                parsed = json.loads(message.content)
            except ValueError:
                continue
            if isinstance(parsed, dict) and "world_id" in parsed:
                payload = parsed
                break
    return payload
