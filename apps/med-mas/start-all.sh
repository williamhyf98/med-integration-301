#!/usr/bin/env bash
# Start med-mas frontend (:5142) + backend (:8112) in tmux session med-mas.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

SESSION="${MED_MAS_SESSION:-med-mas}"
BACKEND_PORT="${MED_MAS_API_PORT:-8112}"
FRONTEND_PORT="${MED_MAS_FRONTEND_PORT:-5142}"

# Prefer project conda env, then common locations
if [[ -x /ultrafast_share/huojianfan/conda/envs/med-mas/bin/python ]]; then
  export PATH="/ultrafast_share/huojianfan/conda/envs/med-mas/bin:${PATH:-}"
elif [[ -x /home/huojianfan/miniconda3/bin/python ]]; then
  export PATH="/home/huojianfan/miniconda3/bin:${PATH:-}"
fi

if [[ ! -d "$ROOT/backend" || ! -d "$ROOT/frontend" ]]; then
  echo "Missing apps/med-mas layout under $ROOT"
  exit 1
fi

tmux has-session -t "$SESSION" 2>/dev/null || tmux new-session -d -s "$SESSION" -n mas-backend
for w in mas-backend mas-frontend; do
  tmux select-window -t "$SESSION:$w" 2>/dev/null || tmux new-window -t "$SESSION" -n "$w"
done

tmux send-keys -t "$SESSION:mas-backend" C-c 2>/dev/null || true
sleep 1
tmux send-keys -t "$SESSION:mas-backend" \
  "export REPO_ROOT=\"${REPO_ROOT:-$(cd \"$ROOT/../..\" && pwd)}\" && cd \"$ROOT\" && bash start-backend.sh" C-m

tmux send-keys -t "$SESSION:mas-frontend" C-c 2>/dev/null || true
sleep 1
tmux send-keys -t "$SESSION:mas-frontend" \
  "cd \"$ROOT\" && bash start-dev.sh" C-m

echo "Med-mas started in tmux session '$SESSION'"
echo "  Backend:  http://127.0.0.1:${BACKEND_PORT}/docs"
echo "  Frontend: http://127.0.0.1:${FRONTEND_PORT}/med-mas/"
echo "  Gateway:  /med-mas/  and  /api/med-mas/  (via start-gateway.sh)"
echo "  Attach:   tmux attach -t $SESSION"
