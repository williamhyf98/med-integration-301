#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/lib.sh"
ensure_dirs

echo "停止 med-integration-offline..."
stop_pid_file "gateway" "$RUN_DIR/gateway.pid"
stop_pid_file "med-trauma backend" "$RUN_DIR/trauma.pid"
stop_pid_file "dialogue backend" "$RUN_DIR/dialogue.pid"
