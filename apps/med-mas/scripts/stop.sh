#!/usr/bin/env bash
# ============================================================
# scripts/stop.sh — 优雅停止 med-mas backend
# ------------------------------------------------------------
# 用法：
#   ./scripts/stop.sh                   # 读取 run/med-mas.pid 后 kill
#   ./scripts/stop.sh --force            # 直接 kill -9
#   ./scripts/stop.sh --port 8080        # 无 pid 文件时按端口找
# ============================================================
set -euo pipefail

SCRIPT_DIR="$( cd -- "$( dirname -- "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )"
PROJECT_ROOT="$( cd -- "$SCRIPT_DIR/.." &> /dev/null && pwd )"
RUN_DIR="${PROJECT_ROOT}/run"
PID_FILE="${RUN_DIR}/med-mas.pid"
FRONTEND_PID_FILE="${RUN_DIR}/med-mas-frontend.pid"

FORCE=0
PORT="${APP_PORT:-8080}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --force) FORCE=1; shift ;;
    --port) PORT="$2"; shift 2 ;;
    -h|--help)
      grep -E '^# ' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) echo "unknown arg: $1"; exit 2 ;;
  esac
done

_kill() {
  local pid="$1"
  if [[ "$FORCE" -eq 1 ]]; then
    kill -9 "$pid" 2>/dev/null && echo "==> killed -9 $pid" || echo "kill -9 $pid failed"
  else
    kill -TERM "$pid" 2>/dev/null && echo "==> sent SIGTERM to $pid" || echo "kill $pid failed"
    for i in {1..20}; do
      if kill -0 "$pid" 2>/dev/null; then
        sleep 0.5
      else
        echo "==> process $pid exited"
        return 0
      fi
    done
    echo "==> $pid still alive after 10s; escalate with --force"
    return 1
  fi
}

if [[ -f "$PID_FILE" ]]; then
  PID="$(cat "$PID_FILE")"
  if [[ -n "$PID" ]] && kill -0 "$PID" 2>/dev/null; then
    _kill "$PID"
    rm -f "$PID_FILE"
  else
    echo "==> stale pid file, removing"
    rm -f "$PID_FILE"
  fi
fi

# 同时清理前端（如果是 start_all.sh --daemon 起的）
if [[ -f "$FRONTEND_PID_FILE" ]]; then
  FPID="$(cat "$FRONTEND_PID_FILE")"
  if [[ -n "$FPID" ]] && kill -0 "$FPID" 2>/dev/null; then
    echo "==> stopping frontend pid=$FPID"
    _kill "$FPID" || true
    rm -f "$FRONTEND_PID_FILE"
  else
    rm -f "$FRONTEND_PID_FILE"
  fi
fi

# 如果 PID_FILE 命中且退出成功，直接结束
if [[ -f "$PID_FILE" ]]; then
  :
else
  # 无 pid 文件的后端 fallback：按端口尝试（仅当前端已处理）
  :
fi

# 无 pid 文件时按端口尝试
if command -v lsof >/dev/null 2>&1; then
  PIDS="$(lsof -ti tcp:"$PORT" || true)"
else
  PIDS="$(ss -ltnp 2>/dev/null | awk -v p=":${PORT}" '$4 ~ p {print $NF}' | grep -oE 'pid=[0-9]+' | sed 's/pid=//' || true)"
fi

if [[ -z "$PIDS" ]]; then
  echo "==> nothing listening on port $PORT; nothing to stop"
  exit 0
fi

for pid in $PIDS; do
  _kill "$pid"
done
