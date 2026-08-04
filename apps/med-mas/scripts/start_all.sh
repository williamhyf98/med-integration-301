#!/usr/bin/env bash
# ============================================================
# scripts/start_all.sh — 后端 + 前端 一键起
# ------------------------------------------------------------
# 用法:
#   ./scripts/start_all.sh                # 前台，Ctrl+C 一起停
#   ./scripts/start_all.sh --daemon       # 后台，日志分别 logs/med-mas-{,frontend}.log
#   ./scripts/start_all.sh --backend-only # 只起后端（前端已打包到 frontend/dist/
#                                          由后端一并 mount 到 /；无需 Node）
#
# 前置:
#   1. conda activate med-mas
#   2. (可选前端 dev 模式) cd frontend && npm install     # 首次；要 Node 18+
#   3. .env 已配好 LLM_API_BASE / RAG_API_BASE
#
# 说明:
#   - 后端默认端口 8081（服务器上 8080 常被战创伤 demo 占用）
#   - 若服务器 Node < 18（Vite 7 需要 18+），推荐两种方案：
#       A. 服务器装新 Node：conda install -n med-mas nodejs=20 -c conda-forge
#          然后 cd frontend && rm -rf node_modules && npm install
#       B. 本地 build 后传 dist：在 Windows/Mac 上 npm run build，
#          scp -r frontend/dist qiaoshijiao@server:~/med-mas/frontend/dist
#          然后 --backend-only 启动，浏览器直接访 http://server:8081/
# ============================================================
set -uo pipefail

SCRIPT_DIR="$( cd -- "$( dirname -- "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )"
PROJECT_ROOT="$( cd -- "$SCRIPT_DIR/.." &> /dev/null && pwd )"
LOG_DIR="${PROJECT_ROOT}/logs"
RUN_DIR="${PROJECT_ROOT}/run"
FRONTEND_DIR="${PROJECT_ROOT}/frontend"
mkdir -p "$LOG_DIR" "$RUN_DIR"

DAEMON=0
BACKEND_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --daemon) DAEMON=1 ;;
    --backend-only) BACKEND_ONLY=1 ;;
    -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
  esac
done

BACKEND_PORT="${APP_PORT:-8081}"

# -------- 后端 --------
echo "==> starting backend on port ${BACKEND_PORT} ..."
if [[ "$DAEMON" -eq 1 ]]; then
  bash "$SCRIPT_DIR/start.sh" --daemon
else
  bash "$SCRIPT_DIR/start.sh" &
  BACK_PID=$!
  echo "    backend pid=$BACK_PID (foreground)"
fi

# 稍等后端起来
sleep 2

# -------- backend-only 模式：跳过前端 dev server --------
if [[ "$BACKEND_ONLY" -eq 1 ]]; then
  echo
  echo "===================================================="
  echo "  med-mas backend ready (backend-only mode):"
  echo "    backend  : http://0.0.0.0:${BACKEND_PORT}"
  if [[ -f "${FRONTEND_DIR}/dist/index.html" ]]; then
    echo "    UI       : http://0.0.0.0:${BACKEND_PORT}/   (frontend/dist mounted)"
  else
    echo "    UI       : (frontend/dist 未 build，仅 /api 可用)"
  fi
  echo "    stop     : bash scripts/stop.sh"
  echo "===================================================="
  exit 0
fi

# -------- 前端 dev server --------
if [[ ! -d "$FRONTEND_DIR" ]]; then
  echo "!! frontend/ 目录不存在，跳过前端启动" >&2
  exit 0
fi

# Node 版本检查
if ! command -v node >/dev/null 2>&1; then
  echo "!! node 未安装，跳过前端 dev server" >&2
  echo "   如需前端 UI：" >&2
  echo "     A. 服务器装 Node：conda install -n med-mas nodejs=20 -c conda-forge" >&2
  echo "     B. 本地 build 后上传：npm run build && scp -r dist server:frontend/dist" >&2
  echo "        然后 bash scripts/start_all.sh --backend-only" >&2
  exit 0
fi

NODE_MAJOR="$(node --version 2>/dev/null | sed -E 's/^v([0-9]+).*/\1/')"
if [[ -z "$NODE_MAJOR" || "$NODE_MAJOR" -lt 18 ]]; then
  echo "!! Node 版本 $(node --version) 太老，Vite 7 需要 Node 18+" >&2
  echo "   请升级：conda install -n med-mas nodejs=20 -c conda-forge" >&2
  echo "   或走本地 build 方案 + --backend-only" >&2
  exit 0
fi

if [[ ! -d "$FRONTEND_DIR/node_modules" ]]; then
  echo "!! frontend/node_modules 不存在。请先 cd frontend && npm install" >&2
  exit 0
fi

echo "==> starting frontend dev server (5173, Node $(node --version)) ..."
cd "$FRONTEND_DIR"

if [[ "$DAEMON" -eq 1 ]]; then
  FLOG="$LOG_DIR/med-mas-frontend.log"
  FPID="$RUN_DIR/med-mas-frontend.pid"
  nohup npm run dev -- --host 0.0.0.0 --port 5173 >>"$FLOG" 2>&1 &
  echo $! > "$FPID"
  echo "    frontend pid=$(cat $FPID) log=$FLOG"
  echo
  echo "===================================================="
  echo "  med-mas ready:"
  echo "    backend  : http://0.0.0.0:${BACKEND_PORT}  (health: /healthz)"
  echo "    frontend : http://0.0.0.0:5173"
  echo "    stop     : bash scripts/stop.sh"
  echo "===================================================="
else
  # 前台：起前端；停止时 trap 一起 kill 后端
  trap 'echo "==> stopping..."; kill "$BACK_PID" 2>/dev/null; exit 0' INT TERM
  exec npm run dev -- --host 0.0.0.0 --port 5173
fi
