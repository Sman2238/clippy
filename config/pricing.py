"""USD per million tokens, first-party Claude API rates (checked 2026-12). Update when prices change."""

# model: (input, output, cache_write_5m, cache_read)
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-6": (4.00, 20.00, 5.00, 0.20),
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
    "claude-sonnet-5-6": (2.00, 10.00, 2.50, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}
# Unknown models are billed at the dearest known rate so budgets fail safe.
_FALLBACK = (10.00, 50.00, 12.50, 1.00)


def cost_usd(model: str, input_tokens: int, output_tokens: int, cache_write: int = 0, cache_read: int = 0) -> float:
    i, o, w, r = PRICES.get(model, _FALLBACK)
    if model == "claude-haiku-5-5" and input_tokens + cache_write + cache_read > 100_000:
        i, o, w, r = i * 5, o * 5, w * 5, r * 5
    return (input_tokens * i + output_tokens * o + cache_write * w + cache_read * r) / 1_000_000
