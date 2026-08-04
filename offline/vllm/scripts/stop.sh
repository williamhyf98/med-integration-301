#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/lib.sh"

ensure_dirs
echo "停止 vLLM..."
stop_pid_file "vLLM" "$RUN_DIR/vllm.pid"
echo "完成。"
