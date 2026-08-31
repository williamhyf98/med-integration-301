#!/usr/bin/env bash
# Stop med-mas tmux session and listeners on 8112/5142.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="${REPO_ROOT:-$(cd "$ROOT/../.." && pwd)}"
if [[ -f "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh" ]]; then
  # shellcheck disable=SC1091
  source "$REPO_ROOT/shared/deploy-scripts/load-model-env.sh"
fi
SESSION="${MED_MAS_SESSION:-med-mas}"
BACKEND_PORT="${MED_MAS_API_PORT:-8112}"
FRONTEND_PORT="${MED_MAS_FRONTEND_PORT:-5142}"

if tmux has-session -t "$SESSION" 2>/dev/null; then
  tmux kill-session -t "$SESSION" || true
  echo "Killed tmux session '$SESSION'"
else
  echo "No tmux session '$SESSION'"
fi

# Best-effort free ports
for port in "$BACKEND_PORT" "$FRONTEND_PORT"; do
  if command -v fuser >/dev/null 2>&1; then
    fuser -k "${port}/tcp" 2>/dev/null || true
  fi
done
echo "Med-mas stop done (ports ${BACKEND_PORT}/${FRONTEND_PORT})."
