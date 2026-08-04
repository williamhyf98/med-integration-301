#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/lib.sh"

load_config || true
ensure_dirs

PID_FILE="$RUN_DIR/vllm.pid"
echo "=== vLLM 状态 ==="
if pid_alive "$PID_FILE"; then
  echo "  进程: 运行中 (pid=$(<"$PID_FILE"))"
else
  echo "  进程: 未运行"
fi

if [[ -n "${VLLM_PORT:-}" ]] && port_is_open "${VLLM_PORT}"; then
  echo "  端口 ${VLLM_PORT}: 监听中"
  if http_status "http://127.0.0.1:${VLLM_PORT}/v1/models" >/dev/null 2>&1; then
    echo "  /v1/models: OK"
  else
    echo "  /v1/models: 无响应"
  fi
elif [[ -n "${VLLM_PORT:-}" ]]; then
  echo "  端口 ${VLLM_PORT}: 未监听"
fi

if [[ -f "$LOG_DIR/vllm.log" ]]; then
  echo "  日志: $LOG_DIR/vllm.log ($(wc -l <"$LOG_DIR/vllm.log") 行)"
fi
