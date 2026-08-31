#!/usr/bin/env bash
# Stop dialogue demo tmux session and leftover managed vLLM workers.
# Also stops med-trauma by default (SKIP_MED_TRAUMA_STOP=1 to leave it).
# Also stops med-mas by default (SKIP_MED_MAS_STOP=1 to leave it).
set -u
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
# shellcheck disable=SC1091
source "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh"
BACKEND_DIR="$REPO_ROOT/apps/dialogue/backend"
FRONTEND_DIR="$REPO_ROOT/apps/dialogue/frontend"
SESSION="${SESSION:-med-display-backend}"

echo "Stopping tmux session: $SESSION"
if tmux has-session -t "$SESSION" 2>/dev/null; then
  tmux send-keys -t "$SESSION:backend" C-c 2>/dev/null || true
  tmux send-keys -t "$SESSION:frontend" C-c 2>/dev/null || true
  sleep 2
  tmux kill-session -t "$SESSION" 2>/dev/null || true
  echo "tmux session killed"
else
  echo "tmux session not found"
fi

for p in $(ss -tlnp 2>/dev/null | awk '/:81[0-4][0-9]/ {print}' | sed -n 's/.*pid=\([0-9]*\).*/\1/p' | sort -u); do
  cmd=$(ps -p "$p" -o args= 2>/dev/null || true)
  case "$cmd" in
    *vllm.entrypoints.openai.api_server*|*VLLM::Worker*)
      echo "Killing leftover PID $p"
      kill "$p" 2>/dev/null || true
      ;;
  esac
done

pkill -f "$BACKEND_DIR/serve_vllm.py" 2>/dev/null || true
pkill -f "vite.*$FRONTEND_DIR" 2>/dev/null || true

if [[ "${SKIP_MED_TRAUMA_STOP:-0}" != "1" ]]; then
  bash "$SCRIPT_DIR/stop-med-trauma.sh" || true
fi

if [[ "${SKIP_MED_MAS_STOP:-0}" != "1" ]]; then
  bash "$SCRIPT_DIR/stop-med-mas.sh" || true
fi

echo "Stop done. Check: ss -tln | grep -E ':${DIALOGUE_FRONTEND_PORT}|:${DIALOGUE_BACKEND_PORT}|:${MED_TRAUMA_FRONTEND_PORT}|:${MED_TRAUMA_API_PORT}|:${MED_MAS_FRONTEND_PORT}|:${MED_MAS_API_PORT}'"
