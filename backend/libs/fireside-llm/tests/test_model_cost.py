"""Cached input is billed at the cache-read rate."""

from fireside_llm.models.spec import ModelInfo, ModelSpec
from fireside_llm.purposes import Tier


def _spec(*, cache_read: int | None = None, with_info: bool = True) -> ModelSpec:
    info = ModelInfo(price_cache_read=cache_read) if with_info else None
    return ModelSpec(
        id="openai_compatible:deepseek-flash",
        provider="openai_compatible:deepseek",
        tier=Tier.standard,
        price_in=150_000,
        price_out=600_000,
        info=info,
    )


def test_cache_hit_billed_at_cache_price():
    spec = _spec(cache_read=3_000)
    assert spec.call_cost(1_000_000, 0, 690_000) == 48_570
    assert spec.call_cost(1_000_000, 0, 0) == 150_000


def test_unknown_cache_price_falls_back_to_full():
    assert _spec(with_info=False).call_cost(1_000_000, 0, 690_000) == 150_000
    assert _spec(cache_read=None).call_cost(1_000_000, 0, 690_000) == 150_000


def test_zero_cache_price_is_free_not_unknown():
    assert _spec(cache_read=0).call_cost(1_000_000, 0, 690_000) == 46_500


def test_cache_read_clamped_to_input():
    spec = _spec(cache_read=3_000)
    assert spec.call_cost(100_000, 0, 999_999) == spec.call_cost(100_000, 0, 100_000)


def test_output_tokens_unaffected_by_cache():
    spec = _spec(cache_read=3_000)
    assert spec.call_cost(0, 1_000_000, 0) == 600_000


def test_free_model_costs_zero():
    spec = ModelSpec(id="test:test", provider="test", tier=Tier.standard)
    assert spec.call_cost(1_000_000, 1_000_000, 900_000) == 0
