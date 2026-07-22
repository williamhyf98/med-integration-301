#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/backend"

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "已创建 backend/.env（请按需填写 VLLM_G9V_* 配置）"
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

PORT=$(grep -E '^API_PORT=' .env 2>/dev/null | cut -d= -f2 | tr -d '\r' || echo 8080)
PORT=${PORT:-8080}
echo "启动战创伤后端 API → http://127.0.0.1:${PORT}/docs"
exec "$PYTHON" -m uvicorn main:app --host 0.0.0.0 --port "${PORT}" --reload
