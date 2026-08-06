#!/usr/bin/env bash
set -euo pipefail
cd /app/apps/dialogue/backend
export DEMO_DEFAULT_MODEL="${DEMO_DEFAULT_MODEL:-Qwen3.5-122B-A10B-stage3-16k-ckpt212}"
export DEMO_SKIP_MODEL_STARTUP="${DEMO_SKIP_MODEL_STARTUP:-1}"
export VLLM_122B_API_BASE="${VLLM_122B_API_BASE:-http://10.31.112.47:8000/v1}"
export SERVE_PORT="${SERVE_PORT:-8110}"

case "${1:-backend}" in
  backend)
    exec python3 serve_vllm.py
    ;;
  *)
    exec "$@"
    ;;
esac
