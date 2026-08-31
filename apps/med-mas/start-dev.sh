#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/frontend"

REPO_ROOT="${REPO_ROOT:-$(cd "$ROOT/../.." && pwd)}"
if [[ -f "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh" ]]; then
  # shellcheck disable=SC1091
  source "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh"
fi

PORT="${MED_MAS_FRONTEND_PORT:-5142}"

# Prefer node22 if present (med-mas standalone often needs Node 18+)
if [[ -x /home/huojianfan/.local/node22/bin/node ]]; then
  export PATH="/home/huojianfan/.local/node22/bin:${PATH:-}"
elif [[ -x /home/huojianfan/miniconda3/bin/node ]]; then
  export PATH="/home/huojianfan/miniconda3/bin:${PATH:-}"
fi

if ! command -v node >/dev/null 2>&1; then
  echo "需要 Node 18+。未在 PATH 中找到 node。"
  exit 1
fi
NODE="$(command -v node)"

if [[ ! -d node_modules/vite ]]; then
  echo "安装前端依赖 (npm ci)…"
  npm ci --no-fund --no-audit
fi

echo "使用 $($NODE -v) 启动 med-mas 前端 → http://localhost:${PORT}/med-mas/"
exec "$NODE" node_modules/vite/bin/vite.js --host 0.0.0.0 --port "$PORT" --strictPort
