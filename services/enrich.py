# ========================================================================
#   About This File
# ========================================================================

"""
Fills in the structured fields Google never gave you.

Two passes are available. The local pass infers a type and vibe tags from
your own list names and note wording, costs nothing, and runs instantly.
The model pass sends places to Claude in batches and fills in real prices,
types, vibes, and a short summary. Run the local pass first, then the model
pass over whatever is left.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import re
import sqlite3



# ========================================================================
#   Global Variables
# ========================================================================

TYPE_HINTS = {
    "museum": ["museum", "gallery", "exhibit", "art", "library", "archive",
               "planetarium", "aquarium", "zoo", "observatory"],
    "restaurant": ["restaurant", "eat", "food", "dinner", "lunch", "brunch",
                   "marrow", "taco", "pizza", "ramen", "bbq", "brasserie"],
    "bar":     ["bar", "cocktail", "drinks", "speakeasy", "wine", "brewery"],
    "cafe":    ["cafe", "coffee", "bakery", "pastry", "dessert", "ice cream"],
    "park":    ["park", "garden", "trail", "outdoor", "hike", "beach"],
    "shop":    ["shop", "store", "bookstore", "vintage", "thrift", "market"],
    "theater": ["theater", "theatre", "comedy", "improv", "concert", "show",
                "cinema", "film"],
}

VIBE_HINTS = [
    "weird", "creative", "quirky", "quiet", "cozy", "romantic", "hidden",
    "historic", "artsy", "cheap", "fancy", "casual", "rainy", "outdoor",
    "kid", "late night", "free",
]

# Matches a dollar amount in a note
PRICE_IN_NOTE_RE = re.compile(r"\$\s?(\d{1,3})(?:\.\d\d)?")
FREE_IN_NOTE_RE  = re.compile(r"\bfree\b", re.I)

BATCH_PROMPT = """You are enriching a personal index of places in New York City.

For each place below, return what you can establish. Use null wherever you
are not reasonably confident. Never invent a price you do not know.

Return only a JSON array, one object per place, in the same order, each with:
  id            the id given to you, unchanged
  primary_type  one of museum, restaurant, bar, cafe, park, shop, theater, other
  price_amount  typical cost per person in US dollars as a number, or null
  vibe_tags     up to four short lowercase adjectives, comma separated
  indoor        1 for indoor, 0 for outdoor, null if mixed or unknown
  time_needed   typical visit length in minutes, or null
  kid_friendly  1 or 0, or null
  summary       one sentence, under 20 words, plain and factual
"""



# ========================================================================
#   Local Pass
# ========================================================================

def infer_from_text(blob: str) -> dict | None:
    """
    Guesses a place type, vibe tags, and price from free text

    Args:
        blob (str): List names and note text concatenated

    Returns:
        dict | None: Keys primary_type, vibe_tags, and price_amount, any of which may be None
    """

    lowered = (blob or "").lower()

    primary_type = None
    for candidate, words in TYPE_HINTS.items():
        if any(re.search(rf"\b{re.escape(w)}", lowered) for w in words):
            primary_type = candidate
            break

    vibes = [v for v in VIBE_HINTS if v in lowered]

    price = None
    match = PRICE_IN_NOTE_RE.search(lowered)
    if match:
        price = float(match.group(1))
    elif FREE_IN_NOTE_RE.search(lowered):
        price = 0.0

    return {
        "primary_type": primary_type,
        "vibe_tags":    ",".join(vibes) or None,
        "price_amount": price,
    }


def enrich_locally(conn: sqlite3.Connection, overwrite: bool = False) -> dict:
    """
    Runs the free inference pass across every place

    Args:
        conn (sqlite3.Connection): Open database connection
        overwrite (bool): Replace existing enrichment rows when True

    Returns:
        dict: Counts of rows written and rows considered
    """

    where = "" if overwrite else (
        " WHERE p.id NOT IN (SELECT place_id FROM enrichment"
        " WHERE primary_type IS NOT NULL)"
    )

    rows = conn.execute(
        f"""
        SELECT p.id, p.name, p.note,
               (SELECT GROUP_CONCAT(l.name, ' ')
                  FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                 WHERE pl.place_id = p.id) AS list_names
          FROM places p{where}
        """
    ).fetchall()

    written = 0
    for row in rows:
        blob  = " ".join(filter(None, [row["name"], row["note"], row["list_names"]]))
        guess = infer_from_text(blob)

        if not any(guess.values()):
            continue

        conn.execute(
            """
            INSERT INTO enrichment
                (place_id, primary_type, vibe_tags, price_amount, enriched_at)
            VALUES (?, ?, ?, ?, datetime('now'))
            ON CONFLICT(place_id) DO UPDATE SET
                primary_type = COALESCE(excluded.primary_type, enrichment.primary_type),
                vibe_tags    = COALESCE(excluded.vibe_tags, enrichment.vibe_tags),
                price_amount = COALESCE(excluded.price_amount, enrichment.price_amount),
                enriched_at  = datetime('now')
            """,
            (row["id"], guess["primary_type"], guess["vibe_tags"],
             guess["price_amount"]),
        )
        written += 1

    conn.commit()
    return {"written": written, "considered": len(rows)}



# ========================================================================
#   Model Pass
# ========================================================================

def enrich_with_claude(conn: sqlite3.Connection, api_key: str, model: str, limit: int = 40) -> dict:
    """
    Fills in enrichment fields using Claude for places the local pass missed

    Args:
        conn (sqlite3.Connection): Open database connection
        api_key (str): Anthropic API key
        model (str): Model id to call
        limit (int): Maximum places to send in this run

    Returns:
        dict: Counts of rows updated, plus any error message
    """

    try:
        import anthropic
    except ImportError:
        return {"error": "The anthropic package is not installed", "updated": 0}

    rows = conn.execute(
        """
        SELECT p.id, p.name, p.address, p.note
          FROM places p
          LEFT JOIN enrichment e ON e.place_id = p.id
         WHERE e.summary IS NULL
         LIMIT ?
        """,
        (limit,),
    ).fetchall()

    if not rows:
        return {"updated": 0, "message": "Nothing left to enrich"}

    payload = [
        {"id": r["id"], "name": r["name"], "address": r["address"],
         "note": (r["note"] or "")[:300]}
        for r in rows
    ]

    try:
        client   = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model      = model,
            max_tokens = 4000,
            system     = BATCH_PROMPT,
            messages   = [{"role": "user", "content": json.dumps(payload, indent=1)}],
        )
        raw   = "".join(b.text for b in response.content
                        if getattr(b, "type", "") == "text")
        match = re.search(r"\[.*\]", raw, re.S)
        if not match:
            return {"error": "Model did not return a JSON array", "updated": 0}

        results = json.loads(match.group(0))
    except Exception as error:
        return {"error": str(error), "updated": 0}

    updated = 0
    for item in results:
        conn.execute(
            """
            INSERT INTO enrichment
                (place_id, primary_type, price_amount, vibe_tags, indoor,
                 time_needed, kid_friendly, summary, enriched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(place_id) DO UPDATE SET
                primary_type = COALESCE(excluded.primary_type, enrichment.primary_type),
                price_amount = COALESCE(excluded.price_amount, enrichment.price_amount),
                vibe_tags    = COALESCE(excluded.vibe_tags, enrichment.vibe_tags),
                indoor       = COALESCE(excluded.indoor, enrichment.indoor),
                time_needed  = COALESCE(excluded.time_needed, enrichment.time_needed),
                kid_friendly = COALESCE(excluded.kid_friendly, enrichment.kid_friendly),
                summary      = COALESCE(excluded.summary, enrichment.summary),
                enriched_at  = datetime('now')
            """,
            (item.get("id"), item.get("primary_type"), item.get("price_amount"),
             item.get("vibe_tags"), item.get("indoor"), item.get("time_needed"),
             item.get("kid_friendly"), item.get("summary")),
        )

        # Keep the search index in sync with the summary
        if item.get("summary"):
            conn.execute(
                "UPDATE places_fts SET summary = ? WHERE rowid = ?",
                (item["summary"], item.get("id")),
            )
        updated += 1

    conn.commit()
    return {"updated": updated}