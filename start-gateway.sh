#!/usr/bin/env bash
# Unified gateway (Node reverse proxy, Nginx-equivalent routes).
# Prefer system nginx when installed:
#   sudo nginx -c "$PWD/deploy/nginx/med-integration-301.conf"
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
export PATH="/home/huojianfan/miniconda3/bin:${PATH:-}"

NODE="$(command -v node || true)"
if [[ -z "$NODE" ]]; then
  echo "node not found"
  exit 1
fi

echo "Ensure dialogue (:5140/:8110), med-trauma (:5141/:8111), med-mas (:5142/:8112) are already running."

# 默认端口：显式 GATEWAY_PORT > 非 root 用 4080 > root 用 80
# （勿在 `if ! cmd; then code=$?` 里取退出码：bash 会把 $? 置为 0）
if [[ -n "${GATEWAY_PORT:-}" ]]; then
  PORT="$GATEWAY_PORT"
elif [[ "$(id -u)" -eq 0 ]]; then
  PORT=80
else
  PORT=4080
  echo "Non-root: defaulting to GATEWAY_PORT=4080"
  echo "For real :80 use: sudo GATEWAY_PORT=80 bash start-gateway.sh"
  echo "  or: sudo nginx -c $ROOT/deploy/nginx/med-integration-301.conf"
fi

export GATEWAY_PORT="$PORT"
echo "Starting gateway on :${GATEWAY_PORT}"
exec "$NODE" "$ROOT/shared/gateway/server.mjs"
