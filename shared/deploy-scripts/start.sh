#!/usr/bin/env bash
# Start dialogue frontend + backend; default = remote 122B (no local GPU model load).
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
export PATH="/home/huojianfan/miniconda3/bin:${PATH:-}"

export DEMO_DEFAULT_MODEL="${DEMO_DEFAULT_MODEL:-Qwen3.5-122B-A10B-stage3-16k-ckpt212}"
export DEMO_SKIP_MODEL_STARTUP="${DEMO_SKIP_MODEL_STARTUP:-1}"
export VLLM_122B_API_BASE="${VLLM_122B_API_BASE:-http://10.31.112.47:8000/v1}"
export VLLM_122B_MODEL_ID="${VLLM_122B_MODEL_ID:-Qwen3.5-122B-A10B-stage3-16k-ckpt212}"
export SERVE_PORT="${SERVE_PORT:-8000}"
export FRONTEND_PORT="${FRONTEND_PORT:-5173}"

bash "$SCRIPT_DIR/deploy_demo.sh"

echo ""
echo "Started from: $REPO_ROOT"
echo "  App: apps/dialogue"
echo "  Default model: $DEMO_DEFAULT_MODEL (remote)"
echo "  Frontend: http://127.0.0.1:${FRONTEND_PORT}"
echo "  Backend:  http://127.0.0.1:${SERVE_PORT}/docs"
echo "  tmux:     tmux attach -t med-display-backend"
