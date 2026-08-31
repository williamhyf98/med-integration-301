#!/usr/bin/env bash
# Start med-trauma frontend (:5141) + backend (:8111) in tmux session med-trauma.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
export PATH="/home/huojianfan/miniconda3/bin:${PATH:-}"

# shellcheck disable=SC1091
source "$SCRIPT_DIR/load-model-env.sh"

SESSION="${MED_TRAUMA_SESSION:-med-trauma}"
BACKEND_PORT="${MED_TRAUMA_API_PORT:-8111}"
FRONTEND_PORT="${MED_TRAUMA_FRONTEND_PORT:-5141}"

if [[ ! -d "$REPO_ROOT/apps/med-trauma/backend" || ! -d "$REPO_ROOT/apps/med-trauma/frontend" ]]; then
  echo "Missing apps/med-trauma. Expected frontend/ and backend/ under $REPO_ROOT/apps/med-trauma"
  exit 1
fi

APP_DIR="$REPO_ROOT/apps/med-trauma"

tmux has-session -t "$SESSION" 2>/dev/null || tmux new-session -d -s "$SESSION" -n trauma-backend
for w in trauma-backend trauma-frontend; do
  tmux select-window -t "$SESSION:$w" 2>/dev/null || tmux new-window -t "$SESSION" -n "$w"
done

tmux send-keys -t "$SESSION:trauma-backend" C-c 2>/dev/null || true
sleep 1
tmux send-keys -t "$SESSION:trauma-backend" \
  "export PATH=\"/home/huojianfan/miniconda3/bin:\$PATH\" && export REPO_ROOT=\"$REPO_ROOT\" && source \"$SCRIPT_DIR/load-model-env.sh\" && cd \"$APP_DIR\" && bash start-backend.sh" C-m

tmux send-keys -t "$SESSION:trauma-frontend" C-c 2>/dev/null || true
sleep 1
tmux send-keys -t "$SESSION:trauma-frontend" \
  "export PATH=\"/home/huojianfan/miniconda3/bin:\$PATH\" && export REPO_ROOT=\"$REPO_ROOT\" && cd \"$APP_DIR\" && bash start-dev.sh" C-m

echo "Med-trauma started in tmux session '$SESSION'"
echo "  Backend:  http://127.0.0.1:${BACKEND_PORT}/docs"
echo "  Frontend: http://127.0.0.1:${FRONTEND_PORT}/med-trauma/"
echo "  Builtin:  $DIALOGUE_MODEL_NAME → $DIALOGUE_MODEL_API_BASE ($DIALOGUE_MODEL_ID)"
echo "  Attach:   tmux attach -t $SESSION"
