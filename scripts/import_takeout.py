# ========================================================================
#   About This File
# ========================================================================

"""
Command line importer for Google exports.

Runs the same import the web screen runs, so you can bulk load a Takeout
folder without opening the app. Searching is recursive, so you can point
it straight at an unzipped Takeout folder. Usage:

    python3 scripts/import_takeout.py --dry-run ~/Downloads/Takeout
    python3 scripts/import_takeout.py ~/Downloads/Takeout
    python3 scripts/import_takeout.py "path/to/Want to go.csv"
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
from services        import importers
from services.db     import connect_standalone, init_schema



# ========================================================================
#   Importing Takeout Exports
# ========================================================================

def report_preview(result: dict) -> None:
    """
    Prints one file's dry run summary

    Args:
        result (dict): Output of importers.preview_file

    Returns:
        None
    """

    extras = []
    if result["with_media"]:
        extras.append(f"{result['with_media']} with a video link")
    if result["with_coords"]:
        extras.append(f"{result['with_coords']} with coordinates")

    print(f"  {result['list']}")
    print(f"      {result['found']} places"
          + (", " + ", ".join(extras) if extras else ""))
    print(f"      first entry: {result['sample']}")


def report_import(result: dict) -> None:
    """
    Prints one file's import result

    Args:
        result (dict): Output of importers.import_file

    Returns:
        None
    """

    name = result["list"]
    print(f"  {result['file']} -> {name}")
    print(f"      {result['found']} found, {result['created']} new, "
          f"{result['updated']} merged, {result['linked']} linked")


def main() -> int:
    """
    Imports or previews whatever path was given on the command line

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    config  = get_config()
    args    = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry_run = "--dry-run" in sys.argv

    target = Path(args[0]).expanduser() if args else Path(config.IMPORT_DIR)

    if not target.exists():
        print(f"Nothing at {target}")
        return 1

    conn = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    if target.is_dir():
        results = importers.import_directory(conn, target, dry_run=dry_run)
    elif dry_run:
        results = [importers.preview_file(target)]
    else:
        results = [importers.import_file(conn, target)]

    if not results:
        print(f"No importable files found under {target}")
        conn.close()
        return 1

    print(f"{'Preview of' if dry_run else 'Imported from'} {target}\n")

    total    = 0
    imported = 0

    for result in results:
        if result.get("error"):
            print(f"  skipped  {result['file']}: {result['error']}")
            continue

        total += result["found"]
        imported += 1

        report_preview(result) if dry_run else report_import(result)

    print(f"\n  {total} places across {imported} list files")

    if dry_run:
        print("  Nothing was written. Re-run without --dry-run to import.")

    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())