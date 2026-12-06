from investigator.graph.state import LLMCall

# USD per million tokens (input, output), from Anthropic's price list (December 2026).
PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


def cost_usd(calls: list[LLMCall]) -> float | None:
    """Total cost of the calls, or None if a model has no known price."""
    total = 0.0
    for call in calls:
        price = PRICES_PER_MTOK.get(call.model)
        if price is None:
            return None
        total += (call.input_tokens * price[0] + call.output_tokens * price[1]) / 1_000_000
    return total
