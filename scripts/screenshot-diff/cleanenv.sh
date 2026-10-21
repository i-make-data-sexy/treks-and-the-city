#!/bin/bash

# Runs a command with a wiped environment and throwaway values only, so
# the harness's server can never see a real .env, database, or API key.
# The fake keys make any outbound call fail harmlessly, and
# FLASK_ENV=testing keeps get_config() off ProdConfig.
#
# Usage: cleanenv.sh <worktree> <sqlite file> <command...>

WT="$1"; DB="$2"; shift 2

# The /import/ screen renders this path back onto the page. Pinned
# beside the database, outside either worktree, so that text comes out
# byte-identical on both sides instead of naming whichever worktree is
# currently serving it.
IMPORT_DIR="$(dirname "$DB")/imports"

cd "$WT" || exit 1
exec env -i                                                \
    PATH="/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin" \
    HOME="$HOME" LANG=en_US.UTF-8 TZ=UTC                   \
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$WT"             \
    FLASK_ENV=testing                                      \
    SECRET_KEY=screenshot-diff-throwaway-secret            \
    DATABASE_PATH="$DB" CHAT_DB_PATH="" IMPORT_DIR="$IMPORT_DIR" \
    ANTHROPIC_API_KEY=fake GOOGLE_MAPS_API_KEY=fake        \
    GOOGLE_CLIENT_ID="" GOOGLE_CLIENT_SECRET=""             \
    "$@"
