#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

REPO_ROOT="${REPO_ROOT:-$(cd "$ROOT/../.." && pwd)}"
if [[ -f "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh" ]]; then
  # shellcheck disable=SC1091
  source "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh"
fi

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "已创建 apps/med-mas/.env（请按需确认 LLM_* / RAG_*）"
fi

# Prefer med-mas conda env
if [[ -x /ultrafast_share/chenchi_group/huojianfan/conda/envs/med-mas/bin/python ]]; then
  PYTHON=/ultrafast_share/chenchi_group/huojianfan/conda/envs/med-mas/bin/python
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

# Load app .env for APP_PORT / RAG_* etc. Model routing prefers root .env
# (DIALOGUE_MODEL_*) already loaded above; re-assert after app .env.
set -a
# shellcheck disable=SC1091
source "$ROOT/.env"
set +a

# Root builtin default wins for model fallback identity.
if [[ -f "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh" ]]; then
  # Force re-apply aliases from already-exported DIALOGUE_* (do not re-read file over CLI).
  export LLM_API_BASE="${DIALOGUE_MODEL_API_BASE:-${LLM_API_BASE:-}}"
  export LLM_MODEL_NAME="${DIALOGUE_MODEL_ID:-${LLM_MODEL_NAME:-}}"
  export LLM_API_KEY="${VLLM_API_KEY:-${LLM_API_KEY:-EMPTY}}"
fi

PORT="${MED_MAS_API_PORT:-${APP_PORT:-8112}}"
HOST="${APP_HOST:-0.0.0.0}"
echo "启动 med-mas 后端 → http://127.0.0.1:${PORT}/docs  (RAG_ENABLED=${RAG_ENABLED:-false})"
echo "  Builtin model fallback: ${LLM_MODEL_NAME:-?} @ ${LLM_API_BASE:-?}"
cd "$ROOT"
exec "$PYTHON" -m uvicorn backend.main:app --host "$HOST" --port "$PORT" --workers 1 --log-level info
