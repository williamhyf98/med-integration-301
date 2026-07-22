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

PORT="${GATEWAY_PORT:-80}"
echo "Ensure dialogue (:5173/:8000) and med-trauma (:5180/:8080) are already running."

# Auto-fallback when :80 needs root
if [[ -z "${GATEWAY_PORT:-}" && "$PORT" = "80" ]]; then
  if ! "$NODE" -e "require('net').createServer().listen(80).on('listening',function(){this.close();process.exit(0)}).on('error',function(e){process.exit(e.code==='EACCES'?77:1)})" 2>/dev/null; then
    code=$?
    if [[ "$code" = "77" ]]; then
      echo "Port 80 requires elevated privileges; falling back to GATEWAY_PORT=3080"
      echo "For real :80 use: sudo GATEWAY_PORT=80 bash start-gateway.sh"
      echo "  or: sudo nginx -c $ROOT/deploy/nginx/med-integration-301.conf"
      PORT=3080
    fi
  fi
fi

export GATEWAY_PORT="$PORT"
echo "Starting gateway on :${GATEWAY_PORT}"
exec "$NODE" "$ROOT/shared/gateway/server.mjs"
