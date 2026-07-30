#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/lib.sh"
load_config

failed=0
for item in \
  "dialogue:$RUN_DIR/dialogue.pid:http://127.0.0.1:$DIALOGUE_PORT/models" \
  "trauma:$RUN_DIR/trauma.pid:http://127.0.0.1:$TRAUMA_PORT/health" \
  "gateway:$RUN_DIR/gateway.pid:http://127.0.0.1:$GATEWAY_PORT/dialogue/"; do
  name="${item%%:*}"
  rest="${item#*:}"
  pid_file="${rest%%:http*}"
  url="http${rest#*http}"
  if pid_alive "$pid_file" && http_status "$url" >/dev/null 2>&1; then
    echo "✓ $name 正常（pid $(<"$pid_file")）"
  else
    echo "✗ $name 未运行或健康检查失败"
    failed=1
  fi
done

exit "$failed"
