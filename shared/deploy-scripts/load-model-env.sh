#!/usr/bin/env bash
# Load repo-root .env for builtin default model settings.
# Safe to `source` multiple times. Does not override already-exported vars.
#
# Expected: REPO_ROOT is set by the caller.
# Optional: MED301_ENV_FILE=/path/to/.env

if [[ -z "${REPO_ROOT:-}" ]]; then
  echo "[load-model-env] REPO_ROOT is not set" >&2
  return 1 2>/dev/null || exit 1
fi

_MED301_ENV_FILE="${MED301_ENV_FILE:-$REPO_ROOT/.env}"

_med301_load_env_file() {
  local file="$1"
  [[ -f "$file" ]] || return 0
  local line key val
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    [[ -z "${line//[[:space:]]/}" ]] && continue
    [[ "$line" =~ ^[[:space:]]*# ]] && continue
    if [[ "$line" =~ ^([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]]; then
      key="${BASH_REMATCH[1]}"
      val="${BASH_REMATCH[2]}"
      if [[ "$val" =~ ^\"(.*)\"$ ]]; then
        val="${BASH_REMATCH[1]}"
      elif [[ "$val" =~ ^\'(.*)\'$ ]]; then
        val="${BASH_REMATCH[1]}"
      fi
      # Do not clobber vars already present in the environment.
      if [[ -z "${!key+x}" ]]; then
        export "$key=$val"
      fi
    fi
  done < "$file"
}

_med301_load_env_file "$_MED301_ENV_FILE"

# Normalize / fill aliases so dialogue + trauma/mas share one builtin default.
_default_name="${DIALOGUE_MODEL_NAME:-Qwen3.5-122B-A10B-stage3-16k-ckpt212}"
_default_base="${DIALOGUE_MODEL_API_BASE:-${VLLM_122B_API_BASE:-http://10.31.112.47:8000/v1}}"
_default_base="${_default_base%/}"
if [[ "$_default_base" != */v1 ]]; then
  _default_base="${_default_base}/v1"
fi
_default_id="${DIALOGUE_MODEL_ID:-${VLLM_122B_MODEL_ID:-$_default_name}}"

export DIALOGUE_MODEL_NAME="${DIALOGUE_MODEL_NAME:-$_default_name}"
export DIALOGUE_MODEL_API_BASE="${DIALOGUE_MODEL_API_BASE:-$_default_base}"
export DIALOGUE_MODEL_ID="${DIALOGUE_MODEL_ID:-$_default_id}"
export DEMO_DEFAULT_MODEL="${DEMO_DEFAULT_MODEL:-$DIALOGUE_MODEL_NAME}"
export VLLM_API_KEY="${VLLM_API_KEY:-EMPTY}"
export DEMO_SKIP_MODEL_STARTUP="${DEMO_SKIP_MODEL_STARTUP:-1}"

# Legacy aliases used by older start/deploy scripts
export VLLM_122B_API_BASE="${VLLM_122B_API_BASE:-$DIALOGUE_MODEL_API_BASE}"
export VLLM_122B_MODEL_ID="${VLLM_122B_MODEL_ID:-$DIALOGUE_MODEL_ID}"

# Keep trauma / med-mas fallback env aligned with the shared builtin default.
# (Primary routing still comes from dialogue registry; these are fallbacks.)
export VLLM_G9V_BASE_URL="${VLLM_G9V_BASE_URL:-$DIALOGUE_MODEL_API_BASE}"
export VLLM_G9V_MODEL="${VLLM_G9V_MODEL:-$DIALOGUE_MODEL_ID}"
export VLLM_G9V_API_KEY="${VLLM_G9V_API_KEY:-$VLLM_API_KEY}"
export LLM_API_BASE="${LLM_API_BASE:-$DIALOGUE_MODEL_API_BASE}"
export LLM_MODEL_NAME="${LLM_MODEL_NAME:-$DIALOGUE_MODEL_ID}"
export LLM_API_KEY="${LLM_API_KEY:-$VLLM_API_KEY}"

# War-trauma RAG (dialogue). Paths must come from env — no absolute defaults in code.
export WAR_TRAUMA_RAG_DIR="${WAR_TRAUMA_RAG_DIR:-/local_data/medical/Med-Rag/UltraRAG}"
export WAR_TRAUMA_EMB_BASE="${WAR_TRAUMA_EMB_BASE:-http://127.0.0.1:65507/v1}"
export WAR_TRAUMA_EMB_MODEL="${WAR_TRAUMA_EMB_MODEL:-qwen3-vl-embedding}"
export WAR_TRAUMA_TOP_K="${WAR_TRAUMA_TOP_K:-3}"
export WAR_TRAUMA_MIN_SCORE="${WAR_TRAUMA_MIN_SCORE:-0.75}"

# ------------------------------------------------------------
# 端口（命令行 export > 根目录 .env > 下列默认）
# GATEWAY_PORT 留空时：start-all / start-gateway 按「非 root 4080 / root 80」处理。
# ------------------------------------------------------------
export DIALOGUE_FRONTEND_PORT="${DIALOGUE_FRONTEND_PORT:-${FRONTEND_PORT:-5140}}"
export DIALOGUE_BACKEND_PORT="${DIALOGUE_BACKEND_PORT:-${SERVE_PORT:-8110}}"
export MED_TRAUMA_FRONTEND_PORT="${MED_TRAUMA_FRONTEND_PORT:-5141}"
export MED_TRAUMA_API_PORT="${MED_TRAUMA_API_PORT:-${API_PORT:-8111}}"
export MED_MAS_FRONTEND_PORT="${MED_MAS_FRONTEND_PORT:-5142}"
export MED_MAS_API_PORT="${MED_MAS_API_PORT:-${APP_PORT:-8112}}"

# 旧脚本别名与网关 upstream
export FRONTEND_PORT="$DIALOGUE_FRONTEND_PORT"
export SERVE_PORT="$DIALOGUE_BACKEND_PORT"
export APP_PORT="$MED_MAS_API_PORT"
export DIALOGUE_FE="${DIALOGUE_FE:-127.0.0.1:${DIALOGUE_FRONTEND_PORT}}"
export DIALOGUE_BE="${DIALOGUE_BE:-127.0.0.1:${DIALOGUE_BACKEND_PORT}}"
export TRAUMA_FE="${TRAUMA_FE:-127.0.0.1:${MED_TRAUMA_FRONTEND_PORT}}"
export TRAUMA_BE="${TRAUMA_BE:-127.0.0.1:${MED_TRAUMA_API_PORT}}"
export MED_MAS_FE="${MED_MAS_FE:-127.0.0.1:${MED_MAS_FRONTEND_PORT}}"
export MED_MAS_BE="${MED_MAS_BE:-127.0.0.1:${MED_MAS_API_PORT}}"

# 开发前端跨应用跳转（Vite 会打进 import.meta.env）
export VITE_DIALOGUE_FE_PORT="$DIALOGUE_FRONTEND_PORT"
export VITE_TRAUMA_FE_PORT="$MED_TRAUMA_FRONTEND_PORT"
export VITE_MED_MAS_FE_PORT="$MED_MAS_FRONTEND_PORT"
export VITE_BACKEND_TARGET="${VITE_BACKEND_TARGET:-http://127.0.0.1:${MED_MAS_API_PORT}}"

unset _default_name _default_base _default_id
