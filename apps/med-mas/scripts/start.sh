#!/usr/bin/env bash
# ============================================================
# scripts/start.sh — med-mas backend 启动脚本（服务器 bash）
# ------------------------------------------------------------
# 用法：
#   ./scripts/start.sh                     # 前台运行（推荐初次调试）
#   ./scripts/start.sh --daemon            # 后台运行，写 log 与 pid
#   ./scripts/start.sh --workers 4         # 覆盖 worker 数
#
# 说明：
#   1. 严格按团队常量清单 `export` 所有核心 env；
#      业务代码通过 backend/core/config.py 强类型读取。
#   2. 若同名 env 已经在 shell 中导出，本脚本不会覆盖 —— 允许
#      运维在特定环境用真实值替换默认。
# ============================================================
set -euo pipefail

# -------- 路径 --------
SCRIPT_DIR="$( cd -- "$( dirname -- "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )"
PROJECT_ROOT="$( cd -- "$SCRIPT_DIR/.." &> /dev/null && pwd )"
LOG_DIR="${PROJECT_ROOT}/logs"
RUN_DIR="${PROJECT_ROOT}/run"
mkdir -p "$LOG_DIR" "$RUN_DIR"

# -------- 参数 --------
DAEMON=0
WORKERS="${WORKERS:-1}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --daemon) DAEMON=1; shift ;;
    --workers) WORKERS="$2"; shift 2 ;;
    -h|--help)
      grep -E '^# ' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) echo "unknown arg: $1"; exit 2 ;;
  esac
done

# =========================================================
# 1. 大模型 (LLM) 服务配置（团队常量清单）
#    只有在环境未定义时才注入默认值，允许运维覆盖。
# =========================================================
export LLM_API_BASE="${LLM_API_BASE:-http://10.31.112.47:8000/v1}"
export LLM_MODEL_NAME="${LLM_MODEL_NAME:-Qwen3.5-122B-A10B-stage3-16k-ckpt212}"
export LLM_API_KEY="${LLM_API_KEY:-EMPTY}"
export LLM_TEMPERATURE="${LLM_TEMPERATURE:-0.1}"

# =========================================================
# 2. 知识底座 (UltraRAG) 服务配置
# =========================================================
export RAG_API_BASE="${RAG_API_BASE:-http://127.0.0.1:18080}"
export RAG_ENABLED="${RAG_ENABLED:-false}"

# =========================================================
# 3. 系统容错与流转
# =========================================================
export SYSTEM_MAX_RETRIES="${SYSTEM_MAX_RETRIES:-3}"
export MAX_REFLECTION_ITERATIONS="${MAX_REFLECTION_ITERATIONS:-2}"

# =========================================================
# 4. 应用层默认
# =========================================================
export APP_ENV="${APP_ENV:-prod}"
export APP_HOST="${APP_HOST:-0.0.0.0}"
export APP_PORT="${APP_PORT:-8012}"
export APP_LOG_LEVEL="${APP_LOG_LEVEL:-INFO}"
export APP_LOG_FORMAT="${APP_LOG_FORMAT:-json}"

# 前端 /api/diagnosis/* 相关（可被现场运维覆盖）
export APP_DATA_ROOT="${APP_DATA_ROOT:-data}"
export APP_UPLOADS_DIR="${APP_UPLOADS_DIR:-data/uploads}"
export APP_DB_PATH="${APP_DB_PATH:-data/med-mas.db}"
export APP_MAX_CONCURRENT_CASES="${APP_MAX_CONCURRENT_CASES:-8}"

# =========================================================
# 5. Python 环境
# =========================================================
# 服务器上假定已经激活 conda 环境 med-mas。若未激活则在此处提示。
if ! command -v python >/dev/null 2>&1; then
  echo "python not found. Did you 'conda activate med-mas'?" >&2
  exit 1
fi

# 打印摘要（脱敏）
echo "==> starting med-mas backend"
echo "    LLM_API_BASE              = $LLM_API_BASE"
echo "    LLM_MODEL_NAME            = $LLM_MODEL_NAME"
echo "    LLM_API_KEY               = $(printf '%s' "$LLM_API_KEY" | sed 's/./*/g' | head -c 4)…"
echo "    LLM_TEMPERATURE           = $LLM_TEMPERATURE"
echo "    RAG_API_BASE              = $RAG_API_BASE"
echo "    RAG_ENABLED               = ${RAG_ENABLED:-false}"
echo "    SYSTEM_MAX_RETRIES        = $SYSTEM_MAX_RETRIES"
echo "    MAX_REFLECTION_ITERATIONS = $MAX_REFLECTION_ITERATIONS"
echo "    APP_ENV                   = $APP_ENV"
echo "    APP_HOST:APP_PORT         = $APP_HOST:$APP_PORT"
echo "    APP_DATA_ROOT             = $APP_DATA_ROOT"
echo "    APP_UPLOADS_DIR           = $APP_UPLOADS_DIR"
echo "    APP_DB_PATH               = $APP_DB_PATH"
echo "    APP_MAX_CONCURRENT_CASES  = $APP_MAX_CONCURRENT_CASES"
echo "    workers                   = $WORKERS"

cd "$PROJECT_ROOT"

UVICORN_CMD=(python -m uvicorn backend.main:app
             --host "$APP_HOST"
             --port "$APP_PORT"
             --workers "$WORKERS"
             --log-level "$(echo "$APP_LOG_LEVEL" | tr '[:upper:]' '[:lower:]')"
             --no-access-log)

if [[ "$DAEMON" -eq 1 ]]; then
  LOG_FILE="${LOG_DIR}/med-mas.log"
  PID_FILE="${RUN_DIR}/med-mas.pid"
  echo "==> daemon mode; log=$LOG_FILE pid=$PID_FILE"
  nohup "${UVICORN_CMD[@]}" >>"$LOG_FILE" 2>&1 &
  echo $! > "$PID_FILE"
  echo "==> started (pid=$!)"
else
  exec "${UVICORN_CMD[@]}"
fi
