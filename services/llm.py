# ========================================================================
#   About This File
# ========================================================================

"""
Shared Anthropic client and pricing helpers.

One singleton client, the model ids the chatbot and the search box's
AI-assisted fallback (services/semantic_search.py) call, and a cost
helper that turns a Usage object into cents. Pricing is
Anthropic's current published per-model rate as of this writing; cache
read/write rates aren't separately published for every model, so they're
computed from Anthropic's standard ~0.1x read / ~1.25x write multipliers
on the input rate, the same relationship every current model follows.
"""



# ========================================================================
#   Imports
# ========================================================================

# Third party
import anthropic



# ========================================================================
#   Global Variables
# ========================================================================

SONNET_MODEL = "claude-sonnet-5"
HAIKU_MODEL  = "claude-haiku-4-5-20251001"

# USD per 1M tokens
PRICING      = {
    SONNET_MODEL: {
        "input": 2.0, "output": 10.0,
        "cache_read": 0.20, "cache_write": 2.50,
    },
    HAIKU_MODEL: {
        "input": 1.0, "output": 5.0,
        "cache_read": 0.10, "cache_write": 1.25,
    },
}

_client = None



# ========================================================================
#   Client and Pricing
# ========================================================================

def get_client() -> anthropic.Anthropic:
    """
    Returns the shared Anthropic client, creating it on first use

    Args:
        None

    Returns:
        anthropic.Anthropic: A client with the SDK's default retry policy
    """

    global _client
    if _client is None:
        _client = anthropic.Anthropic(max_retries=3)
    return _client


def usage_cost_cents(model: str, usage: anthropic.types.Usage) -> float:
    """
    Computes what one API response cost, in cents

    Args:
        model (str): The model id the request was billed against
        usage (anthropic.types.Usage): The response's usage object, where input_tokens and output_tokens are always present; cache_read_input_tokens and cache_creation_input_tokens may be absent on a response that used no caching

    Returns:
        float: Cost in cents, or 0.0 when the model has no pricing entry
    """

    rates = PRICING.get(model)
    if not rates:
        return 0.0

    input_tokens  = getattr(usage, "input_tokens", 0) or 0
    output_tokens = getattr(usage, "output_tokens", 0) or 0
    cache_read    = getattr(usage, "cache_read_input_tokens", 0) or 0
    cache_write   = getattr(usage, "cache_creation_input_tokens", 0) or 0

    cost_dollars = (
        input_tokens * rates["input"]
        + output_tokens * rates["output"]
        + cache_read * rates["cache_read"]
        + cache_write * rates["cache_write"]
    ) / 1_000_000

    return cost_dollars * 100