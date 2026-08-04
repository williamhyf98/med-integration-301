#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VLLM_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ARCHIVE="$VLLM_ROOT/runtime/python-runtime.tar.gz"
PYTHON_DIR="$VLLM_ROOT/runtime/python"
MARKER="$PYTHON_DIR/.offline-root"

if [[ -x "$PYTHON_DIR/bin/python" ]] \
  && [[ -f "$MARKER" ]] \
  && [[ "$(<"$MARKER")" == "$VLLM_ROOT" ]]; then
  exit 0
fi

[[ -f "$ARCHIVE" ]] || {
  echo "缺少 Python 运行时归档：$ARCHIVE" >&2
  exit 1
}

echo "初始化可迁移 Python 运行时（conda-pack）..."
rm -rf "$PYTHON_DIR"
mkdir -p "$PYTHON_DIR"
tar -xzf "$ARCHIVE" -C "$PYTHON_DIR"

if [[ -x "$PYTHON_DIR/bin/conda-unpack" ]]; then
  "$PYTHON_DIR/bin/python" "$PYTHON_DIR/bin/conda-unpack"
elif [[ -f "$PYTHON_DIR/bin/conda-unpack" ]]; then
  "$PYTHON_DIR/bin/python" "$PYTHON_DIR/bin/conda-unpack"
fi

printf '%s\n' "$VLLM_ROOT" >"$MARKER"
echo "运行时已就绪：$PYTHON_DIR"
