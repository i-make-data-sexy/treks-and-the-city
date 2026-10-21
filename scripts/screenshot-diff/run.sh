#!/bin/bash

# Proves a change is pixel perfect, or shows exactly what it moved.
# Captures every page at four widths, once signed out and once signed
# in as admin, for two git refs, then diffs the two image sets pixel
# for pixel. Ported from AI Timeline's scripts/screenshot-diff/.
#
# Usage: scripts/screenshot-diff/run.sh <before-ref> <after-ref>
#        e.g. run.sh main sticky-footer
#        run.sh main main   checks the harness itself (must be clean)
#
# AT_SHOTS_HEIGHT sets the window height (default 900). Set it tall
# (e.g. 1400) to see how short pages sit in a tall window.
#
# Safety, by construction:
#   - Each ref runs from a detached git worktree under /tmp/treks-shots,
#     outside the repo and Dropbox, so load_dotenv() never finds a .env.
#   - Both servers run against a scratch SQLite file seeded once from
#     tests/fixtures/seed.py and shared by both sides, never the real
#     data/places.db.
#   - The admin session is a cookie minted with Flask's own signing
#     serializer (scripts/screenshot-diff/mint_cookie.py), not a login
#     this app has no form for.
#   - Chrome aborts every third-party request except fonts, the one
#     CDN the templates load from, and the map's tile server, and
#     replays a cached copy of each on the second side.
#   - Every server and browser run sits under a hard timeout.
#
# Output: /tmp/treks-shots/shots-before, shots-after, and diff/ with a
# red-highlight image for each difference. Exits 1 when anything differs.


set -u
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
HERE="$REPO/scripts/screenshot-diff"
PY="$REPO/venv/bin/python3"
WORK="${AT_SHOTS_DIR:-/tmp/treks-shots}"
HEIGHT="${AT_SHOTS_HEIGHT:-900}"
BEFORE="${1:?before ref}"
AFTER="${2:?after ref}"

case "$WORK" in
    "$REPO"*|*Dropbox*) echo "AT_SHOTS_DIR must be outside the repo and Dropbox"; exit 2 ;;
esac

# The diff needs Pillow, which the app's venv lacks
DIFF_PY="${AT_SHOTS_DIFF_PY:-python3}"
"$DIFF_PY" -c "import PIL" 2>/dev/null || { echo "$DIFF_PY has no Pillow; set AT_SHOTS_DIFF_PY"; exit 2; }

mkdir -p "$WORK"
cd "$REPO" || exit 2


# ================================================
#   Worktrees
# ================================================

for side in before after; do
    ref="$BEFORE"; [ "$side" = after ] && ref="$AFTER"
    git worktree remove --force "$WORK/wt-$side" 2>/dev/null
    git worktree add -q --detach "$WORK/wt-$side" "$ref" || exit 2
    # Throwaway copies of the fixture builder and this harness's own
    # serve.py/mint_cookie.py, run from inside the worktree by relative
    # path, since an older ref being compared may not carry them yet
    mkdir -p "$WORK/wt-$side/tests/fixtures" "$WORK/wt-$side/scripts/screenshot-diff"
    cp "$REPO/tests/fixtures/seed.py" "$WORK/wt-$side/tests/fixtures/seed.py"
    cp "$HERE/serve.py" "$HERE/mint_cookie.py" "$WORK/wt-$side/scripts/screenshot-diff/"
done


# ================================================
#   One Seed, Shared by Both Sides
# ================================================

rm -f "$WORK/seed.db" "$WORK/seed.db-wal" "$WORK/seed.db-shm"
"$PY" "$HERE/hardtimeout.py" 60 "$HERE/cleanenv.sh" "$WORK/wt-before" "$WORK/seed.db" \
    "$PY" tests/fixtures/seed.py "$WORK/seed.db" || exit 2

# One admin cookie, minted against the before side, valid on either
# server since both run with the same SECRET_KEY (set by cleanenv.sh)
ADMIN_COOKIE="$("$PY" "$HERE/hardtimeout.py" 30 "$HERE/cleanenv.sh" "$WORK/wt-before" "$WORK/seed.db" \
    "$PY" scripts/screenshot-diff/mint_cookie.py admin | tail -1)"
[ -n "$ADMIN_COOKIE" ] || { echo "Could not mint the admin cookie"; exit 2; }

# Browser clock, frozen at the same instant on both sides
CLOCK_MS="$(( $(date +%s) * 1000 ))"


# ================================================
#   Capture One Side at a Time
# ================================================

capture() {
    local side="$1" port="$2"
    if curl -s -o /dev/null "http://127.0.0.1:$port/"; then
        echo "Port $port is already in use; stop the old server first"; exit 2
    fi
    cp "$WORK/seed.db" "$WORK/seed-$side.db"
    "$PY" "$HERE/hardtimeout.py" 1200 "$HERE/cleanenv.sh" "$WORK/wt-$side" "$WORK/seed-$side.db" \
        "$PY" scripts/screenshot-diff/serve.py "$port" > "$WORK/server-$side.log" 2>&1 &
    local srv=$!
    for _ in $(seq 1 60); do
        curl -s -o /dev/null "http://127.0.0.1:$port/" && break
        sleep 1
    done
    rm -rf "$WORK/shots-$side"
    "$PY" "$HERE/hardtimeout.py" 1200 "$PY" "$HERE/capture.py" \
        "http://127.0.0.1:$port" "$WORK/shots-$side" "$HEIGHT" "$CLOCK_MS" "$ADMIN_COOKIE"
    kill "$srv" 2>/dev/null
    wait "$srv" 2>/dev/null
}

# Fresh CDN cache, recorded by the before side and replayed by the after
rm -rf "$WORK/cdn-cache"
capture before 5721
capture after 5722


# ================================================
#   Compare the Two Sides
# ================================================

for side in before after; do
    git worktree remove --force "$WORK/wt-$side"
done

"$DIFF_PY" "$HERE/diff.py" "$WORK/shots-before" "$WORK/shots-after" "$WORK/diff"
