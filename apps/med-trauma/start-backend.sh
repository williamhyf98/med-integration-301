#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/backend"

REPO_ROOT="${REPO_ROOT:-$(cd "$ROOT/../.." && pwd)}"
if [[ -f "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh" ]]; then
  # shellcheck disable=SC1091
  source "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh"
fi

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "已创建 backend/.env（端口等本地配置；模型默认见仓库根 .env）"
fi

if [[ -x "$ROOT/backend/.venv/bin/python" ]]; then
  PYTHON="$ROOT/backend/.venv/bin/python"
elif [[ -x "$ROOT/backend/.venv/bin/python3" ]]; then
  PYTHON="$ROOT/backend/.venv/bin/python3"
elif [[ -x /root/miniconda3/envs/Med_display/bin/python3 ]]; then
  PYTHON=/root/miniconda3/envs/Med_display/bin/python3
else
  PYTHON="$(command -v python3)"
  echo "未找到 backend/.venv，使用: $PYTHON"
fi

if ! "$PYTHON" -c "import fastapi" 2>/dev/null; then
  echo "安装 Python 依赖…"
  "$PYTHON" -m pip install -r requirements.txt -q
fi

# App .env may set API_PORT / DEMO_TOKEN; model identity follows root .env.
set -a
# shellcheck disable=SC1091
source "$ROOT/backend/.env"
set +a
export VLLM_G9V_BASE_URL="${DIALOGUE_MODEL_API_BASE:-${VLLM_G9V_BASE_URL:-}}"
export VLLM_G9V_MODEL="${DIALOGUE_MODEL_ID:-${VLLM_G9V_MODEL:-}}"
export VLLM_G9V_API_KEY="${VLLM_API_KEY:-${VLLM_G9V_API_KEY:-EMPTY}}"

PORT=$(grep -E '^API_PORT=' .env 2>/dev/null | cut -d= -f2 | tr -d '\r' || echo 8011)
PORT=${PORT:-8011}
echo "启动战创伤后端 API → http://127.0.0.1:${PORT}/docs"
echo "  Builtin model fallback: ${VLLM_G9V_MODEL:-?} @ ${VLLM_G9V_BASE_URL:-?}"
exec "$PYTHON" -m uvicorn main:app --host 0.0.0.0 --port "${PORT}" --reload
