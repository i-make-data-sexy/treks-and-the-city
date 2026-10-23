# ========================================================================
#   About This File
# ========================================================================

"""
Command line entry point for the enrichment passes.

Usage:
    python3 scripts/enrich.py --local          Free inference from your own notes
    python3 scripts/enrich.py --claude         Fill the rest in with Claude
    python3 scripts/enrich.py --local --claude Run both, local first
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sys
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.config import get_config
from services        import enrich
from services.db     import connect_standalone, init_schema



# ========================================================================
#   Running the Enrichment Passes
# ========================================================================

def main() -> int:
    """
    Runs whichever enrichment passes were requested on the command line

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    config = get_config()
    args   = set(sys.argv[1:])

    if not args:
        args = {"--local"}

    conn = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    if "--local" in args:
        result = enrich.enrich_locally(conn, overwrite="--force" in args)
        print(f"Local pass: {result['written']} of {result['considered']} places enriched")

    if "--claude" in args:
        if not config.ANTHROPIC_API_KEY:
            print("Set ANTHROPIC_API_KEY in .env before running the model pass")
            return 1

        result = enrich.enrich_with_claude(
            conn, config.ANTHROPIC_API_KEY, config.ANTHROPIC_MODEL
        )
        if result.get("error"):
            print(f"Model pass failed: {result['error']}")
            return 1

        print(f"Model pass: {result['updated']} places enriched")

    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())