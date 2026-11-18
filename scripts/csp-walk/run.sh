#!/bin/bash

# Lists every Content Security Policy violation the app's pages cause,
# and every external host they reach, by visiting every page with
# Chrome under the policy the ref ships. An empty violation list means
# no page loses anything to the policy. Reuses the screenshot diff's
# safety setup: the ref runs from a detached worktree under
# /tmp/treks-csp-walk, outside the repo and Dropbox, so no real
# environment file is ever read, the server gets a wiped environment
# and a seeded scratch database, and everything sits under a hard
# timeout. Ported from AI Strategy's and Cloud Kingdom's
# scripts/csp-walk/.
#
# Usage: scripts/csp-walk/run.sh [ref]     (ref defaults to HEAD)
#
# Output: /tmp/treks-csp-walk/report.json, and a summary on stdout,
# including every distinct host every page reached. Exits 1 when any
# violation or JavaScript error turns up.


# ================================================
#   Setup
# ================================================

set -u
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
HERE="$REPO/scripts/csp-walk"
SHOTS="$REPO/scripts/screenshot-diff"
PY="$REPO/venv/bin/python3"
WORK="${TC_CSP_DIR:-/tmp/treks-csp-walk}"
REF="${1:-HEAD}"
PORT=5731

case "$WORK" in
    "$REPO"*|*Dropbox*) echo "TC_CSP_DIR must be outside the repo and Dropbox"; exit 2 ;;
esac

mkdir -p "$WORK"
cd "$REPO" || exit 2


# ================================================
#   Worktree, Database, and Cookies
# ================================================

git worktree remove --force "$WORK/wt" 2>/dev/null
git worktree add -q --detach "$WORK/wt" "$REF" || exit 2

# Throwaway copies of the fixture builder and this harness's own
# serve.py, run from inside the worktree by relative path, since an
# older ref being compared may not carry them yet
mkdir -p "$WORK/wt/tests/fixtures" "$WORK/wt/scripts/screenshot-diff" "$WORK/wt/scripts/csp-walk"
cp "$REPO/tests/fixtures/seed.py" "$WORK/wt/tests/fixtures/seed.py"
cp "$SHOTS/mint_cookie.py" "$WORK/wt/scripts/screenshot-diff/"
cp "$HERE/serve.py" "$HERE/routes.py" "$WORK/wt/scripts/csp-walk/"

rm -f "$WORK/seed.db" "$WORK/seed.db-wal" "$WORK/seed.db-shm"
"$PY" "$SHOTS/hardtimeout.py" 60 "$SHOTS/cleanenv.sh" "$WORK/wt" "$WORK/seed.db" \
    "$PY" tests/fixtures/seed.py "$WORK/seed.db" || exit 2

# One cookie per role, minted against this ref, valid against the
# server below since both run with the same SECRET_KEY (cleanenv.sh)
CHAT_COOKIE="$("$PY" "$SHOTS/hardtimeout.py" 30 "$SHOTS/cleanenv.sh" "$WORK/wt" "$WORK/seed.db" \
    "$PY" scripts/screenshot-diff/mint_cookie.py chat | tail -1)"
ADMIN_COOKIE="$("$PY" "$SHOTS/hardtimeout.py" 30 "$SHOTS/cleanenv.sh" "$WORK/wt" "$WORK/seed.db" \
    "$PY" scripts/screenshot-diff/mint_cookie.py admin | tail -1)"
[ -n "$CHAT_COOKIE" ] && [ -n "$ADMIN_COOKIE" ] || { echo "Could not mint the role cookies"; exit 2; }


# ================================================
#   Server and the Walk
# ================================================

if curl -s -o /dev/null "http://127.0.0.1:$PORT/"; then
    echo "Port $PORT is already in use; stop the old server first"; exit 2
fi

"$PY" "$SHOTS/hardtimeout.py" 900 "$SHOTS/cleanenv.sh" "$WORK/wt" "$WORK/seed.db" \
    "$PY" scripts/csp-walk/serve.py "$PORT" > "$WORK/server.log" 2>&1 &
SRV=$!
for _ in $(seq 1 60); do
    curl -s -o /dev/null "http://127.0.0.1:$PORT/" && break
    sleep 1
done

echo "Walking $REF ($(git rev-parse --short "$REF"))"
echo "Header: $(curl -sI "http://127.0.0.1:$PORT/" | grep -i '^content-security' || echo '(none)')"
rm -f "$WORK/report.json"
"$PY" "$SHOTS/hardtimeout.py" 900 "$PY" "$HERE/walk.py" \
    "http://127.0.0.1:$PORT" "$CHAT_COOKIE" "$ADMIN_COOKIE" "$WORK/report.json"

kill "$SRV" 2>/dev/null
wait "$SRV" 2>/dev/null
git worktree remove --force "$WORK/wt"


# ================================================
#   Summary
# ================================================

if [ ! -s "$WORK/report.json" ]; then
    echo "The walk wrote no report"
    exit 2
fi

"$PY" - "$WORK/report.json" <<'PYEOF'
import json, sys
rows = json.load(open(sys.argv[1]))
bad  = [r for r in rows if r["violations"] or r["console"] or r["errors"]]
hosts = sorted({h for r in rows for h in r["hosts"]})

print(f"\n{len(rows)} visits walked, {len(bad)} with findings")
print(f"\nEvery host reached across all visits ({len(hosts)}):")
for h in hosts:
    print(f"  {h}")

for r in bad:
    print(f"\n{r['page']} ({r['path']}, role {r['role']})")
    for v in r["violations"]:
        print(f"  VIOLATION {v['disposition']} {v['directive']} blocked {v['blocked']!r} "
              f"in {v['source']}:{v['line']} sample {v['sample']!r}")
    for c in r["console"]:
        print(f"  CONSOLE   {c[:240]}")
    for e in r["errors"]:
        print(f"  JS ERROR  {e}")
sys.exit(1 if bad else 0)
PYEOF
