#!/usr/bin/env bash
# Stop med-mas tmux session and listeners.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
APP_DIR="$REPO_ROOT/apps/med-mas"

if [[ -x "$APP_DIR/stop.sh" ]]; then
  exec bash "$APP_DIR/stop.sh" "$@"
fi
echo "Missing $APP_DIR/stop.sh"
exit 1
