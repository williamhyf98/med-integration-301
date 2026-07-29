#!/usr/bin/env bash
# 组装 / 刷新 vllm-offline 发布目录（不含模型权重）
# 使用 conda-pack 打包的 Python+torch+vLLM 运行时。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SKEL="$ROOT/offline/vllm"
BUILD="$ROOT/.vllm-build"
OUT="${1:-/local_data/huojianfan/vllm-offline}"
PACK="$BUILD/python-runtime.tar.gz"
ENV_PREFIX="$BUILD/python-runtime"
CONDA_PACK="${CONDA_PACK:-/root/miniconda3/bin/conda-pack}"

echo "==> 骨架: $SKEL"
echo "==> 输出: $OUT"

if [[ ! -f "$PACK" ]]; then
  if [[ ! -x "$ENV_PREFIX/bin/python" ]]; then
    echo "缺少 $ENV_PREFIX，请先克隆/安装 torch+vLLM 环境" >&2
    exit 1
  fi
  echo "==> conda-pack -> $PACK"
  "$CONDA_PACK" -p "$ENV_PREFIX" -o "$PACK" --ignore-editable-packages --n-threads -1
fi

mkdir -p "$OUT"/{config,scripts,runtime,logs,run}
rsync -a --delete "$SKEL/scripts/" "$OUT/scripts/"
install -m 644 "$SKEL/config.env.example" "$OUT/config/config.env.example"
if [[ ! -f "$OUT/config/config.env" ]]; then
  cp "$OUT/config/config.env.example" "$OUT/config/config.env"
fi
install -m 644 "$SKEL/README.md" "$OUT/README.md"
cp -f "$PACK" "$OUT/runtime/python-runtime.tar.gz"

# 本机调试：解压并 conda-unpack；目标机首次 start 也会 bootstrap
FORCE_UNPACK="${FORCE_UNPACK:-1}"
if [[ "$FORCE_UNPACK" == "1" ]]; then
  echo "==> 解压 runtime/python 并 conda-unpack"
  rm -rf "$OUT/runtime/python"
  mkdir -p "$OUT/runtime/python"
  tar -xzf "$OUT/runtime/python-runtime.tar.gz" -C "$OUT/runtime/python"
  if [[ -f "$OUT/runtime/python/bin/conda-unpack" ]]; then
    "$OUT/runtime/python/bin/python" "$OUT/runtime/python/bin/conda-unpack"
  fi
  printf '%s\n' "$OUT" >"$OUT/runtime/python/.offline-root"
fi

chmod +x "$OUT/scripts/"*.sh
echo "==> 完成: $OUT"
du -sh "$OUT" "$OUT/runtime/python-runtime.tar.gz" 2>/dev/null || true
[[ -d "$OUT/runtime/python" ]] && du -sh "$OUT/runtime/python" || true
