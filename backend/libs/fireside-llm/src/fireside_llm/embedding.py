"""嵌入与嵌入缓存（02-llm.md §4.10）：键 (sha256(text), model)，永不失效（INV-7）。"""

from __future__ import annotations

import hashlib
import logging
import time
from array import array
from collections.abc import Callable, Sequence
from typing import Any

from fireside_kernel.clock import Clock
from fireside_kernel.ids import new_usage_id
from fireside_kernel.money import cost_from_tokens

from fireside_llm import counters
from fireside_llm.errors import ProviderFailure, to_domain_error
from fireside_llm.ledger import UsageLedger
from fireside_llm.limiter import ProviderLimiter
from fireside_llm.purposes import Purpose
from fireside_llm.routing import Router
from fireside_llm.testing import TestProviderControl
from fireside_llm.types import CallContext, UsageRecord

logger = logging.getLogger(__name__)

Runner = Callable[[Callable[[], Any]], Any]  # 带重试执行一次适配器交互


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class EmbeddingService:
    def __init__(
        self,
        *,
        router: Router,
        adapter_for: Callable[[str], Any],
        limiter: ProviderLimiter,
        run_with_retry: Runner,
        ledger: UsageLedger,
        uow_factory: Callable[..., Any],
        clock: Clock,
        batch_size: int = 64,
        timeout_s: float = 120.0,
    ) -> None:
        self.router = router
        self.adapter_for = adapter_for
        self.limiter = limiter
        self.run_with_retry = run_with_retry
        self.ledger = ledger
        self.uow_factory = uow_factory
        self.clock = clock
        self.batch_size = max(1, batch_size)
        self.timeout_s = timeout_s

    def embed(self, texts: Sequence[str], *, ctx: CallContext) -> list[list[float]]:
        if not texts:
            return []
        spec = self.router.resolve_embed()
        hashes = [text_hash(t) for t in texts]
        unique: dict[str, str] = {}
        for h, t in zip(hashes, texts, strict=True):
            unique.setdefault(h, t)
        with self.uow_factory(readonly=True) as u:
            cached = u.embedding_cache.get_many([(h, spec.id) for h in unique])
        vectors: dict[str, list[float]] = {h: v for (h, _m), v in cached.items()}
        missing = [h for h in unique if h not in vectors]
        logger.info(
            "embed %d text(s) model=%s cache_hits=%d misses=%d",
            len(texts),
            spec.id,
            len(unique) - len(missing),
            len(missing),
        )
        if missing:
            # 按缓存精度（float32）返回，保证命中与未命中时结果一致
            computed = [list(array("f", v)) for v in self._compute(spec, [unique[h] for h in missing], ctx)]
            new_items = list(zip(missing, computed, strict=True))
            vectors.update(new_items)
            with self.uow_factory() as u:
                u.embedding_cache.put_many([(h, spec.id, v) for h, v in new_items])
                u.commit()
            logger.debug("embedding cache stored %d vector(s)", len(new_items))
        return [vectors[h] for h in hashes]

    def _compute(self, spec: Any, texts: list[str], ctx: CallContext) -> list[list[float]]:
        counters.bump()
        TestProviderControl.check_allowed()
        adapter = self.adapter_for(spec.provider)
        out: list[list[float]] = []
        tokens_in = 0
        outcome = "failed"
        t0 = time.monotonic()
        try:
            with self.limiter.slot(spec.provider):
                for i in range(0, len(texts), self.batch_size):
                    batch = texts[i : i + self.batch_size]
                    res = self.run_with_retry(lambda b=batch: adapter.embed(spec, b, timeout_s=self.timeout_s))
                    tokens_in += res.tokens_in
                    out.extend(res.vectors)
            outcome = "ok"
        except ProviderFailure as exc:
            raise to_domain_error(exc, model=spec.id, purpose=Purpose.embed.value) from exc
        except BaseException as exc:
            if not isinstance(exc, Exception):
                outcome = "cancelled"
            raise
        finally:
            cost = cost_from_tokens(tokens_in, spec.price_in)
            self.ledger.safe_record(
                UsageRecord(
                    id=new_usage_id(),
                    ts=self.clock.now(),
                    purpose=Purpose.embed,
                    provider=spec.provider,
                    model=spec.id,
                    outcome=outcome,
                    modality="embedding",
                    tokens_in=tokens_in,
                    tokens_out=0,
                    units=tokens_in,
                    unit_kind="tokens",
                    cost_usd_micros=cost,
                    cost_unknown=not spec.price_known,
                    latency_ms=int((time.monotonic() - t0) * 1000),
                    world_id=ctx.world_id,
                    channel_id=ctx.channel_id,
                    branch_id=ctx.branch_id,
                    act_id=ctx.act_id,
                    run_id=ctx.run_id,
                    seat_id=ctx.seat_id,
                    job_id=ctx.job_id,
                    trace_id=ctx.trace_id,
                )
            )
        return out
