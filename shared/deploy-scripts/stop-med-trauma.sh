#!/usr/bin/env bash
# Stop med-trauma tmux session and listeners on 8111/5141.
set -u
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
APP_DIR="$REPO_ROOT/apps/med-trauma"
SESSION="${MED_TRAUMA_SESSION:-med-trauma}"

echo "Stopping tmux session: $SESSION"
if tmux has-session -t "$SESSION" 2>/dev/null; then
  tmux send-keys -t "$SESSION:trauma-backend" C-c 2>/dev/null || true
  tmux send-keys -t "$SESSION:trauma-frontend" C-c 2>/dev/null || true
  sleep 2
  tmux kill-session -t "$SESSION" 2>/dev/null || true
  echo "tmux session killed"
else
  # Legacy session name from earlier soft-integrate
  if tmux has-session -t med-war-trauma 2>/dev/null; then
    tmux kill-session -t med-war-trauma 2>/dev/null || true
    echo "legacy tmux session med-war-trauma killed"
  else
    echo "tmux session not found"
  fi
fi

pkill -f "$APP_DIR/backend.*uvicorn" 2>/dev/null || true
pkill -f "uvicorn main:app.*8111" 2>/dev/null || true
pkill -f "vite.*$APP_DIR/frontend" 2>/dev/null || true
fuser -k 8111/tcp 2>/dev/null || true
fuser -k 5141/tcp 2>/dev/null || true

echo "Med-trauma stop done. Check: ss -tln | grep -E ':5141|:8111'"
