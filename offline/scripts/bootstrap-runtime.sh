#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
OFFLINE_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ARCHIVE="$OFFLINE_ROOT/runtime/python-runtime.tar.gz"
PYTHON_DIR="$OFFLINE_ROOT/runtime/python"
MARKER="$PYTHON_DIR/.offline-root"

run_conda_unpack() {
  if [[ -f "$PYTHON_DIR/bin/conda-unpack" ]]; then
    "$PYTHON_DIR/bin/python" "$PYTHON_DIR/bin/conda-unpack"
  fi
  printf '%s' "$OFFLINE_ROOT" >"$MARKER"
}

# 已解压且路径未变：无需任何处理（不联网）
if [[ -x "$PYTHON_DIR/bin/python" ]] \
  && [[ -f "$MARKER" ]] \
  && [[ "$(<"$MARKER")" == "$OFFLINE_ROOT" ]]; then
  exit 0
fi

# 已随包带上 runtime/python，仅因目录搬迁导致前缀变化：就地 conda-unpack，不再整包解压
if [[ -x "$PYTHON_DIR/bin/python" ]]; then
  echo "修复可迁移 Python 运行时前缀（就地 conda-unpack，不联网）..."
  run_conda_unpack
  echo "Python 运行时已就绪：$PYTHON_DIR"
  exit 0
fi

[[ -f "$ARCHIVE" ]] || {
  echo "缺少 Python 运行时：$PYTHON_DIR 与归档 $ARCHIVE 均不可用" >&2
  exit 1
}

echo "初始化可迁移 Python 运行时（从归档解压，不联网）..."
rm -rf "$PYTHON_DIR"
mkdir -p "$PYTHON_DIR"
tar -xzf "$ARCHIVE" -C "$PYTHON_DIR"
run_conda_unpack
echo "Python 运行时已就绪：$PYTHON_DIR"
