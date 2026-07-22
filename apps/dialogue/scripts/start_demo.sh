#!/usr/bin/env bash
# Start the model comparison demo: 2 vLLM instances + FastAPI backend
# Usage: bash start_demo.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="/root/miniconda3/envs/Med_display/bin/python3"
SESSION="med-demo"

QWEN_PATH="/local_data/work/MedEvalKit/Med_model/Qwen3.5-9B"
FT_PATH="/local_data/work/MedEvalKit/Med_model/0417-49000"

VLLM_PORT_BASE=8100    # Qwen3.5-9B
VLLM_PORT_FT=8102      # 49000
BACKEND_PORT=8000
GPU_BASE="4"
GPU_FT="5"

tmux kill-session -t "$SESSION" 2>/dev/null || true
tmux new-session -d -s "$SESSION" -n vllm-base

# Pane 0: vLLM for Qwen3.5-9B (GPU 4)
tmux send-keys -t "$SESSION:vllm-base" "\
CUDA_VISIBLE_DEVICES=$GPU_BASE $PYTHON -m vllm.entrypoints.openai.api_server \
  --model $QWEN_PATH \
  --port $VLLM_PORT_BASE \
  --tensor-parallel-size 1 \
  --max-model-len 32768 \
  --gpu-memory-utilization 0.85 \
  --trust-remote-code \
  --reasoning-parser qwen3" Enter

# Window 1: vLLM for 49000 (GPU 5)
tmux new-window -t "$SESSION" -n vllm-ft
tmux send-keys -t "$SESSION:vllm-ft" "\
CUDA_VISIBLE_DEVICES=$GPU_FT $PYTHON -m vllm.entrypoints.openai.api_server \
  --model $FT_PATH \
  --port $VLLM_PORT_FT \
  --tensor-parallel-size 1 \
  --max-model-len 32768 \
  --gpu-memory-utilization 0.85 \
  --trust-remote-code \
  --reasoning-parser qwen3" Enter

# Window 2: FastAPI backend (delay start to let vLLM load)
tmux new-window -t "$SESSION" -n backend
tmux send-keys -t "$SESSION:backend" "\
echo 'Waiting 60s for vLLM to load...' && sleep 60 && \
cd $SCRIPT_DIR && \
VLLM_PORT=$VLLM_PORT_BASE VLLM_GPUS=$GPU_BASE \
VLLM_49000_PORT=$VLLM_PORT_FT \
SERVE_PORT=$BACKEND_PORT \
$PYTHON serve_vllm.py" Enter

echo "=== Demo started in tmux session '$SESSION' ==="
echo "  vLLM Qwen3.5-9B : GPU $GPU_BASE, port $VLLM_PORT_BASE"
echo "  vLLM 49000       : GPU $GPU_FT, port $VLLM_PORT_FT"
echo "  Backend          : port $BACKEND_PORT"
echo ""
echo "  Compare page: http://<host>:$BACKEND_PORT/compare"
echo ""
echo "  Attach: tmux attach -t $SESSION"
