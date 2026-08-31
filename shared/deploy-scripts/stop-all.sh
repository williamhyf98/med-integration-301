#!/usr/bin/env bash
# 一键停止 med-integration-301 全栈（dialogue + med-trauma + med-mas + gateway）
set -u
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
# shellcheck disable=SC1091
source "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh"
GATEWAY_PID_FILE="${REPO_ROOT}/run/gateway.pid"

echo "停止子系统…"
bash "$SCRIPT_DIR/stop.sh" || true

echo "停止网关…"
if [[ -f "$GATEWAY_PID_FILE" ]]; then
  pid="$(cat "$GATEWAY_PID_FILE" 2>/dev/null || true)"
  if [[ -n "${pid:-}" ]] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    sleep 1
    kill -9 "$pid" 2>/dev/null || true
    echo "  gateway pid $pid 已停"
  fi
  rm -f "$GATEWAY_PID_FILE"
fi

# 兜底：按命令行特征杀 Node 网关（避免 pid 文件丢失）
pkill -f "$REPO_ROOT/shared/gateway/server.mjs" 2>/dev/null || true

echo "Stop-all done. Check: ss -tln | grep -E ':${DIALOGUE_FRONTEND_PORT}|:${DIALOGUE_BACKEND_PORT}|:${MED_TRAUMA_FRONTEND_PORT}|:${MED_TRAUMA_API_PORT}|:${MED_MAS_FRONTEND_PORT}|:${MED_MAS_API_PORT}|:${GATEWAY_PORT:-4080}|:80 '"
