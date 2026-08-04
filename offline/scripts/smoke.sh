#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
bash "$SCRIPT_DIR/bootstrap-runtime.sh"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/lib.sh"
load_config

fail() { echo "✗ $*" >&2; exit 1; }
pass() { echo "✓ $*"; }

[[ -x "$NODE" ]] || fail "目录内 Node 不可执行：$NODE"
[[ -x "$PYTHON" ]] || fail "目录内 Python 不可执行：$PYTHON"
[[ ! -e "$OFFLINE_ROOT/app/med-mas" ]] || fail "offline 包不应包含 med-mas"
[[ -f "$OFFLINE_ROOT/static/dialogue/index.html" ]] || fail "缺少 dialogue dist"
[[ -f "$OFFLINE_ROOT/static/med-trauma/index.html" ]] || fail "缺少 med-trauma dist"

"$PYTHON" - <<'PY'
import fastapi, fitz, lxml, numpy, openai, pydicom, pypdf, requests, uvicorn, wfdb
from PIL import Image
print("Python runtime imports OK")
PY
pass "Python 依赖完整"

if "$NODE" "$OFFLINE_ROOT/scripts/scan-text.mjs" \
  '/root/miniconda|/ultrafast_share|/home/huojianfan/.local/node22' \
  "$OFFLINE_ROOT/scripts/start.sh" "$OFFLINE_ROOT/scripts/stop.sh" \
  "$OFFLINE_ROOT/scripts/status.sh" "$OFFLINE_ROOT/scripts/lib.sh" \
  "$OFFLINE_ROOT/scripts/bootstrap-runtime.sh" \
  "$OFFLINE_ROOT/config" "$OFFLINE_ROOT/gateway"; then
  fail "运行脚本仍含目录外运行时绝对路径"
fi
pass "启动脚本不依赖旧绝对路径"

if "$NODE" "$OFFLINE_ROOT/scripts/scan-text.mjs" \
  'med-mas|VITE_MED_MAS' \
  "$OFFLINE_ROOT/static/dialogue" "$OFFLINE_ROOT/static/med-trauma"; then
  fail "前端构建产物仍含 med-mas 入口"
fi
pass "前端构建产物无 med-mas"

"$NODE" -e "
  const base=process.argv[1].replace(/\/$/,'');
  const id=process.argv[2];
  fetch(base+'/models',{signal:AbortSignal.timeout(10000)})
    .then(r=>r.json()).then(d=>{
      if(!(d.data||[]).some(x=>x.id===id)) process.exit(1);
    }).catch(()=>process.exit(1));
" "$LLM_API_BASE" "$LLM_MODEL_ID" || fail "27B vLLM 不可达或 model id 不匹配"
pass "27B vLLM 可达"

if [[ "${1:-}" == "--running" ]]; then
  bash "$SCRIPT_DIR/status.sh" || fail "运行中服务检查失败"
  for name in dialogue trauma gateway; do
    pid_file="$RUN_DIR/$name.pid"
    pid_alive "$pid_file" || fail "$name pid 不存在"
    exe="$(readlink -f "/proc/$(<"$pid_file")/exe" 2>/dev/null || true)"
    [[ "$exe" == "$OFFLINE_ROOT/"* ]] || fail "$name 使用了目录外可执行文件：$exe"
  done
  pass "所有服务进程均使用 offline 目录内运行时"
fi

echo "离线包冒烟检查通过。"
