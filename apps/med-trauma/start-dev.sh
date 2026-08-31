#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/frontend"

REPO_ROOT="${REPO_ROOT:-$(cd "$ROOT/../.." && pwd)}"
if [[ -f "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh" ]]; then
  # shellcheck disable=SC1091
  source "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh"
fi

PORT="${MED_TRAUMA_FRONTEND_PORT:-5141}"
export PATH="/home/huojianfan/miniconda3/bin:${PATH:-}"

if ! command -v node >/dev/null 2>&1; then
  echo "需要 Node。未在 PATH 中找到 node。"
  exit 1
fi
NODE="$(command -v node)"

if [[ ! -d node_modules/vite ]]; then
  echo "安装前端依赖 (npm ci)…"
  npm ci --no-fund --no-audit
fi

echo "使用 $($NODE -v) 启动战创伤前端 → http://localhost:${PORT}/med-trauma/"
exec "$NODE" node_modules/vite/bin/vite.js --host 0.0.0.0 --port "$PORT" --strictPort
