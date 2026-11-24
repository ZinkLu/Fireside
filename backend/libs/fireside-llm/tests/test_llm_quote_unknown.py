"""Distinguish unknown prices from free calls."""

from dataclasses import asdict
from unittest.mock import AsyncMock, Mock

import pytest
from fireside_kernel.ids import new_usage_id
from fireside_llm.models.spec import ModelSpec
from fireside_llm.purposes import Tier
from fireside_llm.quote import QuoteEstimator
from fireside_llm.testing import TestProviderControl
from fireside_llm.types import CallContext, QuoteItem, QuotePlan, UsageQuery, UsageRecord


@pytest.mark.parametrize(
    ("price_in", "price_out", "local", "provider", "unknown", "subtotal"),
    [
        (None, None, False, "openai_compatible:remote", True, 0),
        (1_000_000, None, False, "openai_compatible:remote", True, 4000),
        (None, 4_000_000, False, "openai_compatible:remote", True, 1200),
        (0, 0, False, "openai_compatible:remote", False, 0),
        (None, None, True, "openai_compatible:local", False, 0),
        (None, None, False, "test", False, 0),
    ],
)
async def test_quote_preserves_unknown_price(price_in, price_out, local, provider, unknown, subtotal):
    TestProviderControl.forbid_all_calls()
    spec = ModelSpec(
        id=f"{provider}:model",
        provider=provider,
        tier=Tier.standard,
        price_in=price_in,
        price_out=price_out,
        local=local,
    )
    estimator = QuoteEstimator(
        Mock(resolve=Mock(return_value=spec)),
        Mock(recent_by_purpose=AsyncMock(return_value=[])),
    )
    quote = await estimator.quote(QuotePlan(items=(QuoteItem(purpose="seat_turn"),)), CallContext())
    assert quote.cost_unknown is unknown
    assert quote.calls[0].cost_unknown is unknown
    assert quote.total_usd_micros == subtotal
    assert asdict(quote)["cost_unknown"] is unknown


async def test_mixed_quote_keeps_known_subtotal_and_unknown_flag():
    specs = [
        ModelSpec(id="remote:known", provider="remote", tier=Tier.standard, price_in=1_000_000, price_out=4_000_000),
        ModelSpec(id="remote:unknown", provider="remote", tier=Tier.standard),
    ]
    estimator = QuoteEstimator(
        Mock(resolve=Mock(side_effect=specs)),
        Mock(recent_by_purpose=AsyncMock(return_value=[])),
    )
    quote = await estimator.quote(
        QuotePlan(
            items=(QuoteItem(purpose="seat_turn", count=2), QuoteItem(purpose="summary_draft")), parallel_factor=2
        ),
        CallContext(),
    )
    assert quote.cost_unknown is True
    assert [line.cost_unknown for line in quote.calls] == [False, True]
    assert quote.total_usd_micros == 2 * 2 * (4000 + 300 * 4)


async def test_empty_or_zero_count_quote_has_no_unknown_charge():
    estimator = QuoteEstimator(
        Mock(resolve=Mock(return_value=ModelSpec(id="remote:model", provider="remote", tier=Tier.standard))),
        Mock(recent_by_purpose=AsyncMock(return_value=[])),
    )
    for plan in [QuotePlan(), QuotePlan(items=(QuoteItem(purpose="seat_turn", count=0),))]:
        quote = await estimator.quote(plan, CallContext())
        assert quote.cost_unknown is False
        assert quote.total_usd_micros == 0


async def test_game_ledger_totals_preserve_unknown_price(env):
    async with env.write() as u:
        for unknown, cost in [(True, 0), (False, 125_000)]:
            await u.usage.add(
                UsageRecord(
                    id=new_usage_id(),
                    ts=env.clock.now(),
                    purpose="seat_turn",
                    provider="remote",
                    game_id="gam_unknown",
                    cost_usd_micros=cost,
                    cost_unknown=unknown,
                )
            )
    aggregate = await env.repos.usage.aggregate(UsageQuery(game_id="gam_unknown"))
    assert aggregate.cost_unknown is True
    assert aggregate.cost_usd_micros == 125_000
    assert aggregate.calls == 2
