#!/usr/bin/env bash

set -u

unset http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck disable=SC1091
source "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh"

BACKEND_DIR="$REPO_ROOT/apps/dialogue/backend"
FRONTEND_DIR="$REPO_ROOT/apps/dialogue/frontend"
REPORT="$REPO_ROOT/.deploy_report.txt"
SESSION="med-display-backend"
PYTHON_BIN="${PYTHON_BIN:-/root/miniconda3/envs/Med_display/bin/python3}"
ENV_BIN_DIR="$(dirname "$PYTHON_BIN")"

SERVE_PORT="${SERVE_PORT:-8110}"
FRONTEND_PORT="${FRONTEND_PORT:-5140}"
VLLM_PORT="${VLLM_PORT:-8100}"
VLLM_GPUS="${VLLM_GPUS:-6,7}"
VLLM_LINGSHU_GPUS="${VLLM_LINGSHU_GPUS:-0,1}"
DEMO_DEFAULT_MODEL="${DEMO_DEFAULT_MODEL:-Qwen3.5-122B-A10B-stage3-16k-ckpt212}"
DEMO_SKIP_MODEL_STARTUP="${DEMO_SKIP_MODEL_STARTUP:-1}"
VLLM_122B_API_BASE="${VLLM_122B_API_BASE:-http://10.31.112.47:8000/v1}"
VLLM_122B_MODEL_ID="${VLLM_122B_MODEL_ID:-Qwen3.5-122B-A10B-stage3-16k-ckpt212}"
DIALOGUE_MODEL_NAME="${DIALOGUE_MODEL_NAME:-$DEMO_DEFAULT_MODEL}"
DIALOGUE_MODEL_API_BASE="${DIALOGUE_MODEL_API_BASE:-$VLLM_122B_API_BASE}"
DIALOGUE_MODEL_ID="${DIALOGUE_MODEL_ID:-$VLLM_122B_MODEL_ID}"
VLLM_API_KEY="${VLLM_API_KEY:-EMPTY}"
SQLITE_BUSY_TIMEOUT_MS="${SQLITE_BUSY_TIMEOUT_MS:-5000}"
BACKEND_START_TIMEOUT="${BACKEND_START_TIMEOUT:-240}"
VLLM_LOG_DIR="${VLLM_LOG_DIR:-$BACKEND_DIR/runtime_logs/vllm}"

mkdir -p "$VLLM_LOG_DIR"

echo "=== Deploy started at $(date) ===" > "$REPORT"
echo "Repo root: $REPO_ROOT" >> "$REPORT"
echo "Backend dir: $BACKEND_DIR" >> "$REPORT"
echo "Frontend dir: $FRONTEND_DIR" >> "$REPORT"
echo "Backend entry: serve_vllm.py" >> "$REPORT"
echo "Default model: $DEMO_DEFAULT_MODEL" >> "$REPORT"
echo "Dialogue builtin: $DIALOGUE_MODEL_NAME → $DIALOGUE_MODEL_API_BASE ($DIALOGUE_MODEL_ID)" >> "$REPORT"
echo "Skip local model startup: $DEMO_SKIP_MODEL_STARTUP" >> "$REPORT"
echo "VLLM log dir: $VLLM_LOG_DIR" >> "$REPORT"
echo "" >> "$REPORT"

echo "--- GPU status ---" >> "$REPORT"
nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader -i 0,1,6,7 >> "$REPORT" 2>&1 || echo "nvidia-smi unavailable" >> "$REPORT"

echo "--- tmux sessions ---" >> "$REPORT"
tmux ls >> "$REPORT" 2>&1 || echo "no tmux" >> "$REPORT"

echo "--- Existing processes ---" >> "$REPORT"
pgrep -af "serve_vllm|vllm.entrypoints.openai.api_server" >> "$REPORT" 2>&1 || echo "none found" >> "$REPORT"

tmux has-session -t "$SESSION" 2>/dev/null || tmux new-session -d -s "$SESSION" -n backend
for w in backend frontend; do
  tmux select-window -t "$SESSION:$w" 2>/dev/null || tmux new-window -t "$SESSION" -n "$w"
done
echo "tmux session ensured" >> "$REPORT"

echo "--- Start backend ---" >> "$REPORT"
tmux send-keys -t "$SESSION:backend" C-c 2>/dev/null || true
sleep 2
tmux send-keys -t "$SESSION:backend" \
  "unset http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY && export PATH=\"/home/huojianfan/miniconda3/bin:\$PATH\" && cd \"$BACKEND_DIR\" && SERVE_PORT=$SERVE_PORT VLLM_PORT=$VLLM_PORT VLLM_GPUS=$VLLM_GPUS VLLM_LINGSHU_GPUS=$VLLM_LINGSHU_GPUS SQLITE_BUSY_TIMEOUT_MS=$SQLITE_BUSY_TIMEOUT_MS VLLM_PYTHON=\"$PYTHON_BIN\" VLLM_LOG_DIR=\"$VLLM_LOG_DIR\" DEMO_DEFAULT_MODEL=\"$DEMO_DEFAULT_MODEL\" DEMO_SKIP_MODEL_STARTUP=\"$DEMO_SKIP_MODEL_STARTUP\" DIALOGUE_MODEL_NAME=\"$DIALOGUE_MODEL_NAME\" DIALOGUE_MODEL_API_BASE=\"$DIALOGUE_MODEL_API_BASE\" DIALOGUE_MODEL_ID=\"$DIALOGUE_MODEL_ID\" VLLM_API_KEY=\"$VLLM_API_KEY\" VLLM_122B_API_BASE=\"$VLLM_122B_API_BASE\" VLLM_122B_MODEL_ID=\"$VLLM_122B_MODEL_ID\" VLLM_397B_API_BASE=\"$VLLM_122B_API_BASE\" VLLM_397B_MODEL_ID=Qwen3.5-397B-A17B-GPTQ-Int4 WAR_TRAUMA_RAG_DIR=\"${WAR_TRAUMA_RAG_DIR}\" WAR_TRAUMA_EMB_BASE=\"${WAR_TRAUMA_EMB_BASE}\" WAR_TRAUMA_EMB_MODEL=\"${WAR_TRAUMA_EMB_MODEL}\" WAR_TRAUMA_TOP_K=\"${WAR_TRAUMA_TOP_K}\" WAR_TRAUMA_MIN_SCORE=\"${WAR_TRAUMA_MIN_SCORE}\" \"$PYTHON_BIN\" serve_vllm.py" C-m

for i in $(seq 1 "$BACKEND_START_TIMEOUT"); do
  if curl -s "http://127.0.0.1:${SERVE_PORT}/models" 2>/dev/null | grep -q '"models"'; then
    echo "backend ready after ${i}s" >> "$REPORT"
    break
  fi
  if [ "$i" = "$BACKEND_START_TIMEOUT" ]; then
    echo "backend TIMEOUT after ${i}s" >> "$REPORT"
  fi
  sleep 1
done

echo "--- Start frontend ---" >> "$REPORT"
tmux send-keys -t "$SESSION:frontend" C-c 2>/dev/null || true
sleep 1
tmux send-keys -t "$SESSION:frontend" \
  "export PATH=\"/home/huojianfan/miniconda3/bin:$ENV_BIN_DIR:\$PATH\" && export REPO_ROOT=\"$REPO_ROOT\" && source \"$REPO_ROOT/shared/deploy-scripts/load-model-env.sh\" && cd \"$FRONTEND_DIR\" && npm run dev -- --host 0.0.0.0 --port \$DIALOGUE_FRONTEND_PORT --strictPort" C-m
sleep 8

echo "" >> "$REPORT"
echo "--- Verification ---" >> "$REPORT"

echo "Backend /models:" >> "$REPORT"
curl -s "http://127.0.0.1:${SERVE_PORT}/models" | head -c 400 >> "$REPORT" 2>&1
echo "" >> "$REPORT"

echo "Backend /vllm/status:" >> "$REPORT"
curl -s "http://127.0.0.1:${SERVE_PORT}/vllm/status" | head -c 600 >> "$REPORT" 2>&1
echo "" >> "$REPORT"

LATEST_VLLM_LOG=$(ls -1t "$VLLM_LOG_DIR"/*.log 2>/dev/null | head -n 1 || true)
echo "Latest managed vLLM log: ${LATEST_VLLM_LOG:-none}" >> "$REPORT"

echo "Chat test (${DEMO_DEFAULT_MODEL}):" >> "$REPORT"
CHAT_OUT=$(curl -s --max-time 30 -X POST "http://127.0.0.1:${SERVE_PORT}/chat" \
  -F "prompt=你好，简单回答" \
  -F "session_id=deploy-test-$(date +%s)" \
  -F "model=${DEMO_DEFAULT_MODEL}" \
  -F "stream=true" \
  -F "use_system_prompt=false" \
  -F "enable_think=false" \
  -F "max_tokens=32" 2>&1)
echo "$CHAT_OUT" | head -c 500 >> "$REPORT"
echo "" >> "$REPORT"

echo "" >> "$REPORT"
echo "=== Deploy finished at $(date) ===" >> "$REPORT"
cat "$REPORT"
