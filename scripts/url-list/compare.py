# ========================================================================
#   About This File
# ========================================================================

"""
Diffs two JSON captures from capture.py and prints what changed, by label.

Usage: python3 compare.py <before.json> <after.json>

Exits 0 when every check matches and 1 when anything differs, so a
step's "done when" can gate on it; the step's report still reads each
difference by eye, since a change here can be the one the step
approved.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import sys



# ========================================================================
#   The Comparison
# ========================================================================

FIELDS = ("status", "location", "canonical", "og_url", "robots")


def main() -> None:
    """
    Prints every field that differs between the two captures, by label

    Args:
        None

    Returns:
        None
    """

    before_path, after_path = sys.argv[1], sys.argv[2]

    with open(before_path) as handle:
        before = {row["label"]: row for row in json.load(handle)}
    with open(after_path) as handle:
        after = {row["label"]: row for row in json.load(handle)}

    changed = False
    for label in sorted(set(before) | set(after)):
        b, a = before.get(label), after.get(label)
        if b is None or a is None:
            print(f"{label}: only in {'after' if b is None else 'before'}")
            changed = True
            continue
        for field in FIELDS:
            if b.get(field) != a.get(field):
                print(f"{label}.{field}: {b.get(field)!r} -> {a.get(field)!r}")
                changed = True

    if not changed:
        print(f"{len(after)} checks compared, 0 differ")

    sys.exit(1 if changed else 0)


if __name__ == "__main__":
    main()