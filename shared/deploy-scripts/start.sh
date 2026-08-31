#!/usr/bin/env bash
# Start dialogue frontend + backend; default = remote 122B (no local GPU model load).
# Optional: START_MED_TRAUMA=1 also starts apps/med-trauma.
# Optional: START_MED_MAS=1 also starts apps/med-mas.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
export PATH="/home/huojianfan/miniconda3/bin:${PATH:-}"

# shellcheck disable=SC1091
source "$SCRIPT_DIR/load-model-env.sh"

export DEMO_DEFAULT_MODEL="${DEMO_DEFAULT_MODEL:-Qwen3.5-122B-A10B-stage3-16k-ckpt212}"
export DEMO_SKIP_MODEL_STARTUP="${DEMO_SKIP_MODEL_STARTUP:-1}"
export VLLM_122B_API_BASE="${VLLM_122B_API_BASE:-http://10.31.112.47:8000/v1}"
export VLLM_122B_MODEL_ID="${VLLM_122B_MODEL_ID:-Qwen3.5-122B-A10B-stage3-16k-ckpt212}"
export SERVE_PORT="${DIALOGUE_BACKEND_PORT:-${SERVE_PORT:-8110}}"
export FRONTEND_PORT="${DIALOGUE_FRONTEND_PORT:-${FRONTEND_PORT:-5140}}"

bash "$SCRIPT_DIR/deploy_demo.sh"

if [[ "${START_MED_TRAUMA:-0}" == "1" ]]; then
  echo ""
  echo "START_MED_TRAUMA=1 → starting apps/med-trauma…"
  bash "$SCRIPT_DIR/start-med-trauma.sh"
fi

if [[ "${START_MED_MAS:-0}" == "1" ]]; then
  echo ""
  echo "START_MED_MAS=1 → starting apps/med-mas…"
  bash "$SCRIPT_DIR/start-med-mas.sh"
fi

echo ""
echo "Started from: $REPO_ROOT"
echo "  App: apps/dialogue"
echo "  Default model: $DEMO_DEFAULT_MODEL (remote)"
echo "  Builtin:  $DIALOGUE_MODEL_NAME → $DIALOGUE_MODEL_API_BASE ($DIALOGUE_MODEL_ID)"
echo "  Frontend: http://127.0.0.1:${FRONTEND_PORT}/dialogue/"
echo "  Backend:  http://127.0.0.1:${SERVE_PORT}/docs"
echo "  tmux:     tmux attach -t med-display-backend"
if [[ "${START_MED_TRAUMA:-0}" == "1" ]]; then
  echo "  Med-trauma FE: http://127.0.0.1:${MED_TRAUMA_FRONTEND_PORT}/med-trauma/"
  echo "  Med-trauma BE: http://127.0.0.1:${MED_TRAUMA_API_PORT}/docs"
fi
if [[ "${START_MED_MAS:-0}" == "1" ]]; then
  echo "  Med-mas FE: http://127.0.0.1:${MED_MAS_FRONTEND_PORT}/med-mas/"
  echo "  Med-mas BE: http://127.0.0.1:${MED_MAS_API_PORT}/docs"
fi
