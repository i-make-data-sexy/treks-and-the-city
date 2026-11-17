# ========================================================================
#   About This File
# ========================================================================

"""
Asks Claude, with live web search, a narrow factual question about a
place, currently just whether it has a restroom. A plain model call
with no search would be guessing from training data, but a live search
almost always turns up a real answer for anywhere with a website, a
review, or a listing anywhere online.

Distinct from services/enrich.py (fills in price/vibe fields in bulk
from Claude's own knowledge, no search) and services/semantic_search.py
(matches a search box query to real listings by id, also no search).
This is the one place in the app that gives Claude a tool.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import re



# ========================================================================
#   Restroom Lookup
# ========================================================================

def _street_name(address: str | None) -> str:
    """
    Pulls just the street name out of a formatted address, the way you'd say it out loud

    Args:
        address (str | None): A formatted address, or None

    Returns:
        str: The street name, or an empty string when there is no address to read
    """

    if not address:
        return ""

    street = address.split(",")[0].strip()
    return re.sub(r"^\d+[a-z]?\s*", "", street, flags=re.I)


def lookup_restroom(name: str, address: str | None, api_key: str, model: str) -> dict:
    """
    Asks Claude to search the web and answer whether a place has a restroom

    Args:
        name (str): The place's name
        address (str | None): The place's formatted address, or None
        api_key (str): Anthropic API key
        model (str): Model id to call

    Returns:
        dict: {"status": "ok", "verdict": "yes"/"no"/"unclear", "note": "..."}, or {"status": "error", "detail": "..."}
    """

    try:
        import anthropic
    except ImportError:
        return {"status": "error", "detail": "The anthropic package is not installed"}

    system = (
        "You answer one narrow factual question about a real-world place "
        "using web search, then reply with exactly one line of JSON and "
        "nothing else: "
        '{"has_restroom": true|false|null, "note": "a short reason, one sentence"}. '
        "Use true only when a source clearly says the place has a restroom "
        "customers or visitors can use. Use false only when a source clearly "
        "says it does not (e.g. a small counter-service spot with no seating "
        "or facilities). Use null when search turns up nothing conclusive "
        "either way."
    )

    street = _street_name(address)
    query  = f"Does {name} on {street} have a restroom?" if street \
        else f"Does {name} have a restroom?"

    try:
        client   = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model      = model or "claude-sonnet-5",
            max_tokens = 1024,
            system     = system,
            tools      = [{
                "type":     "web_search_20260209",
                "name":     "web_search",
                "max_uses": 3,
            }],
            messages   = [{"role": "user", "content": query}],
        )
    except Exception as error:
        return {"status": "error", "detail": str(error)}

    text = "".join(
        block.text for block in response.content
        if getattr(block, "type", "") == "text"
    )

    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return {"status": "error", "detail": "No JSON in Claude's reply"}

    try:
        parsed = json.loads(match.group(0))
    except ValueError:
        return {"status": "error", "detail": "Could not parse Claude's reply"}

    has_restroom = parsed.get("has_restroom")
    if has_restroom is True:
        verdict = "yes"
    elif has_restroom is False:
        verdict = "no"
    else:
        verdict = "unclear"

    return {
        "status":  "ok",
        "verdict": verdict,
        "note":    (parsed.get("note") or "").strip(),
    }