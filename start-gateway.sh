#!/usr/bin/env bash
# Unified gateway (Node reverse proxy, Nginx-equivalent routes).
# Prefer system nginx when installed:
#   sudo nginx -c "$PWD/deploy/nginx/med-integration-301.conf"
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$ROOT"
export PATH="/home/huojianfan/miniconda3/bin:${PATH:-}"

NODE="$(command -v node || true)"
if [[ -z "$NODE" ]]; then
  echo "node not found"
  exit 1
fi

# shellcheck disable=SC1091
source "$ROOT/shared/deploy-scripts/load-model-env.sh"

echo "Ensure subsystems are already running:"
echo "  dialogue  FE :${DIALOGUE_FRONTEND_PORT}  BE :${DIALOGUE_BACKEND_PORT}"
echo "  trauma    FE :${MED_TRAUMA_FRONTEND_PORT}  BE :${MED_TRAUMA_API_PORT}"
echo "  med-mas   FE :${MED_MAS_FRONTEND_PORT}  BE :${MED_MAS_API_PORT}"

# 默认端口：显式 GATEWAY_PORT（含根目录 .env）> 非 root 用 4080 > root 用 80
if [[ -n "${GATEWAY_PORT:-}" ]]; then
  PORT="$GATEWAY_PORT"
elif [[ "$(id -u)" -eq 0 ]]; then
  PORT=80
else
  PORT=4080
  echo "Non-root: defaulting to GATEWAY_PORT=4080"
  echo "Override: GATEWAY_PORT=5080 bash start-gateway.sh  or  set GATEWAY_PORT in .env"
  echo "  or: sudo nginx -c $ROOT/deploy/nginx/med-integration-301.conf"
fi

export GATEWAY_PORT="$PORT"
echo "Starting gateway on :${GATEWAY_PORT}"
echo "  /dialogue/     → ${DIALOGUE_FE}"
echo "  /med-trauma/   → ${TRAUMA_FE}"
echo "  /med-mas/      → ${MED_MAS_FE}"
exec "$NODE" "$ROOT/shared/gateway/server.mjs"
