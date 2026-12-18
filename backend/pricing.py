"""2026 run-cost card for the control plane.

Haiku $0.10 / $0.50 per million input/output tokens.
Sonnet $2.00 / $10.00.
Cache write 1.25x the input rate. Cache read 0.10x.
E2B Firecracker $0.000014 per sandbox second.
"""

from __future__ import annotations

HAIKU_INPUT = 0.10
HAIKU_OUTPUT = 0.50
SONNET_INPUT = 2.00
SONNET_OUTPUT = 10.00
CACHE_WRITE_MULTIPLIER = 1.25
CACHE_READ_MULTIPLIER = 0.10
E2B_USD_PER_SECOND = 0.000014


def rates_for(model: str) -> tuple[float, float]:
    if "haiku" in model.lower():
        return HAIKU_INPUT, HAIKU_OUTPUT
    return SONNET_INPUT, SONNET_OUTPUT


def token_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_write_tokens: int,
    cache_read_tokens: int,
) -> float:
    pin, pout = rates_for(model)
    return (
        input_tokens * pin
        + cache_write_tokens * pin * CACHE_WRITE_MULTIPLIER
        + cache_read_tokens * pin * CACHE_READ_MULTIPLIER
        + output_tokens * pout
    ) / 1_000_000


def cache_hit_pct(input_tokens: int, cache_write_tokens: int, cache_read_tokens: int) -> float:
    total = input_tokens + cache_write_tokens + cache_read_tokens
    if total <= 0:
        return 0.0
    return 100.0 * cache_read_tokens / total


def cache_read_savings_pct(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_write_tokens: int,
    cache_read_tokens: int,
) -> float:
    """Dollar savings of cache reads versus paying the full input rate for those tokens."""
    pin, pout = rates_for(model)
    gross = (
        (input_tokens + cache_write_tokens + cache_read_tokens) * pin + output_tokens * pout
    ) / 1_000_000
    if gross <= 0:
        return 0.0
    discount = cache_read_tokens * pin * (1.0 - CACHE_READ_MULTIPLIER) / 1_000_000
    write_premium = cache_write_tokens * pin * (CACHE_WRITE_MULTIPLIER - 1.0) / 1_000_000
    saved = discount - write_premium
    return max(0.0, 100.0 * saved / gross)


def sandbox_usd(seconds: float, mode: str) -> float:
    if mode != "e2b":
        return 0.0
    return max(0.0, seconds) * E2B_USD_PER_SECOND
