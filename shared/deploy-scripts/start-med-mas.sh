#!/usr/bin/env bash
# Start med-mas frontend (:5142) + backend (:8012) in tmux session med-mas.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
APP_DIR="$REPO_ROOT/apps/med-mas"

if [[ ! -d "$APP_DIR" ]]; then
  echo "Missing apps/med-mas at $APP_DIR"
  exit 1
fi

exec bash "$APP_DIR/start-all.sh" "$@"
