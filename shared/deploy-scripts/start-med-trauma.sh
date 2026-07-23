#!/usr/bin/env bash
# Start med-trauma frontend (:5141) + backend (:8011) in tmux session med-trauma.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
APP_DIR="$REPO_ROOT/apps/med-trauma"
export PATH="/home/huojianfan/miniconda3/bin:${PATH:-}"

SESSION="${MED_TRAUMA_SESSION:-med-trauma}"
BACKEND_PORT="${MED_TRAUMA_API_PORT:-8011}"
FRONTEND_PORT="${MED_TRAUMA_FRONTEND_PORT:-5141}"

if [[ ! -d "$APP_DIR/backend" || ! -d "$APP_DIR/frontend" ]]; then
  echo "Missing apps/med-trauma. Expected frontend/ and backend/ under $APP_DIR"
  exit 1
fi

tmux has-session -t "$SESSION" 2>/dev/null || tmux new-session -d -s "$SESSION" -n trauma-backend
for w in trauma-backend trauma-frontend; do
  tmux select-window -t "$SESSION:$w" 2>/dev/null || tmux new-window -t "$SESSION" -n "$w"
done

tmux send-keys -t "$SESSION:trauma-backend" C-c 2>/dev/null || true
sleep 1
tmux send-keys -t "$SESSION:trauma-backend" \
  "export PATH=\"/home/huojianfan/miniconda3/bin:\$PATH\" && cd \"$APP_DIR\" && bash start-backend.sh" C-m

tmux send-keys -t "$SESSION:trauma-frontend" C-c 2>/dev/null || true
sleep 1
tmux send-keys -t "$SESSION:trauma-frontend" \
  "export PATH=\"/home/huojianfan/miniconda3/bin:\$PATH\" && cd \"$APP_DIR\" && bash start-dev.sh" C-m

echo "Med-trauma started in tmux session '$SESSION'"
echo "  Backend:  http://127.0.0.1:${BACKEND_PORT}/docs"
echo "  Frontend: http://127.0.0.1:${FRONTEND_PORT}/med-trauma/"
echo "  Attach:   tmux attach -t $SESSION"
