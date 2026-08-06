#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SOURCE_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
OUTPUT="${OUTPUT:-/local_data/huojianfan/med-integration-offline}"
STAGE="${OUTPUT}.building.$$"
WORK="${SOURCE_ROOT}/.offline-build"

NODE_SOURCE="${NODE_SOURCE:-/home/huojianfan/.local/node22}"
CONDA_BIN="${CONDA_BIN:-/root/miniconda3/bin/conda}"
CONDA_PACK="${CONDA_PACK:-/root/miniconda3/bin/conda-pack}"
PY_ENV="$WORK/python-runtime"
RAG_SOURCE="${RAG_SOURCE:-/local_data/medical/Med-Rag/UltraRAG}"
RAG_CORPUS_SRC="$RAG_SOURCE/output/corpus/war_trauma_books_chunks.jsonl"
RAG_EMBEDDING_SRC="$RAG_SOURCE/embedding/war_trauma_books_embedding.npy"

cleanup() {
  rm -rf "$STAGE"
}
trap cleanup EXIT

OUTPUT_NAME="$(basename "$OUTPUT")"
case "$OUTPUT_NAME" in
  med-integration-offline|med-integration-offline-301) ;;
  *)
    echo "为避免误删，OUTPUT 目录名必须是 med-integration-offline 或 med-integration-offline-301" >&2
    exit 1
    ;;
esac
[[ -x "$NODE_SOURCE/bin/node" && -x "$NODE_SOURCE/bin/npm" ]] || {
  echo "Node runtime 不完整：$NODE_SOURCE" >&2
  exit 1
}
[[ -x "$CONDA_BIN" && -x "$CONDA_PACK" ]] || {
  echo "缺少 conda/conda-pack；请通过 CONDA_BIN、CONDA_PACK 指定。" >&2
  exit 1
}
command -v rsync >/dev/null || { echo "构建机缺少 rsync" >&2; exit 1; }
[[ -f "$RAG_CORPUS_SRC" ]] || {
  echo "缺少 RAG corpus：$RAG_CORPUS_SRC（可用 RAG_SOURCE 覆盖）" >&2
  exit 1
}
[[ -f "$RAG_EMBEDDING_SRC" ]] || {
  echo "缺少 RAG embedding：$RAG_EMBEDDING_SRC（可用 RAG_SOURCE 覆盖）" >&2
  exit 1
}

if [[ -e "$OUTPUT" && "${FORCE:-0}" != "1" ]]; then
  echo "$OUTPUT 已存在。确认无需保留后使用 FORCE=1 重建。" >&2
  exit 1
fi

rm -rf "$STAGE" "$WORK"
mkdir -p "$STAGE"/{app,config,data/dialogue/attachments,data/dialogue/runtime_logs,data/rag/output/corpus,data/rag/embedding,gateway,logs,run,runtime,scripts,static}
mkdir -p "$WORK/frontends"

# 在临时副本中 npm ci/build，避免改动源仓（特别是仓内可能存在的 node_modules 软链）。
rsync -a --exclude node_modules --exclude dist \
  "$SOURCE_ROOT/apps/dialogue/frontend/" "$WORK/frontends/dialogue/"
rsync -a --exclude node_modules --exclude dist \
  "$SOURCE_ROOT/apps/med-trauma/frontend/" "$WORK/frontends/med-trauma/"

echo "[1/8] 构建 dialogue 前端..."
(
  export PATH="$NODE_SOURCE/bin:$PATH"
  cd "$WORK/frontends/dialogue"
  npm ci
  VITE_STABLE_DEMO=true \
  VITE_ENABLE_RAG_DEMO=false \
  VITE_ENABLE_ANTAFU_COMPARE=false \
  VITE_ENABLE_MED_MAS=false \
  npm run build
)

echo "[2/8] 构建 med-trauma 前端..."
(
  export PATH="$NODE_SOURCE/bin:$PATH"
  cd "$WORK/frontends/med-trauma"
  npm ci
  VITE_ENABLE_MED_MAS=false \
  npm run build
)

echo "[3/8] 复制应用与静态产物（排除 med-mas）..."
rsync -a --delete "$WORK/frontends/dialogue/dist/" "$STAGE/static/dialogue/"
rsync -a --delete "$WORK/frontends/med-trauma/dist/" "$STAGE/static/med-trauma/"
rsync -a \
  --exclude '__pycache__' --exclude '.pytest_cache' --exclude 'tests' \
  --exclude 'runtime_logs' --exclude 'attachment_store' \
  --exclude '*.db' --exclude '*.db-*' \
  "$SOURCE_ROOT/apps/dialogue/backend/" "$STAGE/app/dialogue-backend/"
rsync -a \
  --exclude '__pycache__' --exclude 'data' --exclude '.env' \
  "$SOURCE_ROOT/apps/med-trauma/backend/" "$STAGE/app/trauma-backend/"
rsync -a "$SOURCE_ROOT/apps/dialogue/docs/" "$STAGE/app/docs/"
# trauma 依赖 shared/python（dialogue_model_registry）
mkdir -p "$STAGE/shared/python"
rsync -a --exclude '__pycache__' \
  "$SOURCE_ROOT/shared/python/" "$STAGE/shared/python/"

cp "$SCRIPT_DIR/gateway.mjs" "$STAGE/gateway/gateway.mjs"
cp "$SCRIPT_DIR/config.env.example" "$STAGE/config/config.env.example"
cp "$SCRIPT_DIR/config.env.example" "$STAGE/config/config.env"
cp "$SCRIPT_DIR/README.md" "$STAGE/README.md"
rsync -a "$SCRIPT_DIR/scripts/" "$STAGE/scripts/"

echo "[4/8] 复制战创伤 RAG 语料与向量..."
cp "$RAG_CORPUS_SRC" "$STAGE/data/rag/output/corpus/war_trauma_books_chunks.jsonl"
cp "$RAG_EMBEDDING_SRC" "$STAGE/data/rag/embedding/war_trauma_books_embedding.npy"

echo "[5/8] 复制目录内 Node runtime..."
if [[ -n "${REUSE_NODE_RUNTIME:-}" ]]; then
  [[ -x "$REUSE_NODE_RUNTIME/bin/node" ]] || {
    echo "REUSE_NODE_RUNTIME 无效：$REUSE_NODE_RUNTIME" >&2
    exit 1
  }
  rsync -a "$REUSE_NODE_RUNTIME/" "$STAGE/runtime/node/"
else
  rsync -a "$NODE_SOURCE/" "$STAGE/runtime/node/"
fi

echo "[6/8] 准备 Python 3.11 runtime..."
if [[ -n "${REUSE_PYTHON_RUNTIME:-}" ]]; then
  [[ -f "$REUSE_PYTHON_RUNTIME" ]] || {
    echo "REUSE_PYTHON_RUNTIME 不是文件：$REUSE_PYTHON_RUNTIME" >&2
    exit 1
  }
  cp "$REUSE_PYTHON_RUNTIME" "$STAGE/runtime/python-runtime.tar.gz"
  if [[ -f "$(dirname "$REUSE_PYTHON_RUNTIME")/python-packages.txt" ]]; then
    cp "$(dirname "$REUSE_PYTHON_RUNTIME")/python-packages.txt" "$STAGE/runtime/python-packages.txt"
  else
    echo "(reused runtime; package list omitted)" >"$STAGE/runtime/python-packages.txt"
  fi
else
  "$CONDA_BIN" create -y -p "$PY_ENV" python=3.11 pip
  "$PY_ENV/bin/python" -m pip install --upgrade pip
  "$PY_ENV/bin/python" -m pip install -r "$SCRIPT_DIR/requirements.offline.txt"
  "$PY_ENV/bin/python" - <<'PY'
import fastapi, fitz, lxml, numpy, openai, pydicom, pypdf, requests, uvicorn, wfdb
from PIL import Image
print("Python dependency smoke OK")
PY
  "$PY_ENV/bin/python" -m pip freeze > "$STAGE/runtime/python-packages.txt"
  "$CONDA_PACK" -p "$PY_ENV" -o "$STAGE/runtime/python-runtime.tar.gz" --force
fi

echo "[7/8] 写入版本与权限..."
git_rev="$(git -C "$SOURCE_ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
cat >"$STAGE/VERSION" <<EOF
name=$OUTPUT_NAME
built_at=$(date -Iseconds)
source_git=$git_rev
platform=$(uname -m)
model_id=G9-V-Med
model_display_name=G9-V-Med
features=rag,no-med-mas
EOF
chmod +x "$STAGE"/scripts/*.sh "$STAGE/runtime/node/bin/node"
chmod 600 "$STAGE/config/config.env"

echo "[8/8] 发布目录并生成校验清单..."
rm -rf "$OUTPUT"
mv "$STAGE" "$OUTPUT"
trap - EXIT
rm -rf "$WORK"

python3 - "$OUTPUT" <<'PY'
import hashlib
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
rows = []
for file in sorted(p for p in root.rglob("*") if p.is_file() and p.name != "checksums.sha256"):
    digest = hashlib.sha256()
    with file.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    rows.append(f"{digest.hexdigest()}  {file.relative_to(root)}")
(root / "checksums.sha256").write_text("\n".join(rows) + "\n", encoding="utf-8")
PY

echo ""
echo "assemble 完成：$OUTPUT"
echo "下一步："
echo "  bash \"$OUTPUT/scripts/smoke.sh\""
echo "  bash \"$OUTPUT/scripts/start.sh\""
