#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "已创建 apps/med-mas/.env（请按需确认 LLM_*）"
fi

# Prefer med-mas conda env
if [[ -x /ultrafast_share/huojianfan/conda/envs/med-mas/bin/python ]]; then
  PYTHON=/ultrafast_share/huojianfan/conda/envs/med-mas/bin/python
elif [[ -x "$ROOT/.venv/bin/python" ]]; then
  PYTHON="$ROOT/.venv/bin/python"
else
  PYTHON="$(command -v python3)"
  echo "未找到 med-mas conda/.venv，使用: $PYTHON"
fi

if ! "$PYTHON" -c "import fastapi, uvicorn" 2>/dev/null; then
  echo "安装 Python 依赖 → $PYTHON -m pip install -r requirements.txt"
  "$PYTHON" -m pip install -r requirements.txt -q
fi

# Load .env into process env (APP_PORT etc.)
set -a
# shellcheck disable=SC1091
source "$ROOT/.env"
set +a

PORT="${APP_PORT:-8012}"
HOST="${APP_HOST:-0.0.0.0}"
echo "启动 med-mas 后端 → http://127.0.0.1:${PORT}/docs  (RAG_ENABLED=${RAG_ENABLED:-false})"
cd "$ROOT"
exec "$PYTHON" -m uvicorn backend.main:app --host "$HOST" --port "$PORT" --workers 1 --log-level info
