#!/usr/bin/env bash
# ============================================================
# scripts/ops/first_run.sh — 新服务器首次启动检查 + 一键起
# ------------------------------------------------------------
# 用法：把仓库 clone 到新服务器 + conda env 建好 + 数据文件
#       用 MobaXterm 拖进去后，执行本脚本自动完成剩余步骤。
#
#   cd ~/med-mas
#   conda activate med-mas
#   bash scripts/ops/first_run.sh
#
# 脚本会：
#   1. 校验 python + 关键依赖（pypdf/pymupdf/openslide/fastapi/langgraph）
#   2. 校验必要目录：data/_bench20（或至少 data/FA001）、frontend/dist
#   3. 校验/生成 .env（首次会 cp .env.example → .env 并让你手动改）
#   4. mkdir logs run 等运行时目录
#   5. 探活 LLM_API_BASE + RAG_API_BASE（可通网络的话）
#   6. stop 老进程（若有）+ start.sh --daemon
#   7. curl /healthz 验证 + 打出前端 bundle hash
# ============================================================
set -uo pipefail

SCRIPT_DIR="$( cd -- "$( dirname -- "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )"
PROJECT_ROOT="$( cd -- "$SCRIPT_DIR/../.." &> /dev/null && pwd )"
cd "$PROJECT_ROOT"

# ---- 颜色 ------------------------------------------------------------
_ok()   { printf '\033[32m✔ %s\033[0m\n' "$*"; }
_warn() { printf '\033[33m⚠ %s\033[0m\n' "$*"; }
_err()  { printf '\033[31m✘ %s\033[0m\n' "$*"; }
_hdr()  { printf '\033[1;34m\n══════ %s ══════\033[0m\n' "$*"; }

# ---- 1) python + 依赖 -----------------------------------------------
_hdr "1/7  Python 环境 & 依赖"
if ! command -v python >/dev/null 2>&1; then
  _err "python 不在 PATH。是否忘了 conda activate <env>？"
  exit 1
fi
_ok "python: $(python --version 2>&1)"
_ok "which : $(which python)"

MISSING=()
for MOD in fastapi uvicorn langgraph pydicom pypdf fitz openslide openai httpx aiofiles aiosqlite pydantic; do
  if ! python -c "import $MOD" >/dev/null 2>&1; then
    MISSING+=("$MOD")
  fi
done
if [ ${#MISSING[@]} -gt 0 ]; then
  _warn "缺少依赖：${MISSING[*]}"
  read -r -p "现在跑 pip install -r requirements.txt？[y/N] " ans
  if [ "${ans,,}" = "y" ]; then
    pip install -q -r requirements.txt
  else
    _err "无法启动，请先补齐依赖后重试"
    exit 1
  fi
else
  _ok "关键依赖全部就绪 (${#MISSING[@]} 个缺失)"
fi

# ---- 2) 必要数据/目录 -----------------------------------------------
_hdr "2/7  数据目录检查"
_check_dir() {
  local p="$1" desc="$2" required="$3"
  if [ -d "$p" ]; then
    # 数比赛数据结构较深（_bench20/FA001_XX/文书资料/xxx.xml = 3 层）
    # 用 find 无 maxdepth 限制扫全量；同时统计顶层病例目录数
    local n_files n_subdirs
    n_files=$(find "$p" -type f 2>/dev/null | wc -l)
    n_subdirs=$(find "$p" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | wc -l)
    if [ "$n_files" -eq 0 ]; then
      _warn "$desc: $p 存在但**空目录**（未拖入文件？）"
    else
      _ok "$desc: $p (顶层 $n_subdirs 个子目录 · 共 $n_files 个文件)"
    fi
  else
    if [ "$required" = "yes" ]; then
      _err "$desc 缺失: $p —— 请用 MobaXterm 拖上来"
      MISSING_DATA=1
    else
      _warn "$desc 未提供: $p (可选)"
    fi
  fi
}
MISSING_DATA=0
_check_dir "frontend/dist" "前端构建产物"       "yes"
_check_dir "data/_bench20" "演示数据 (20 例)"   "no"
_check_dir "data/FA001"    "单例样例 (pytest)" "no"

if [ ! -d "data/_bench20" ] && [ ! -d "data/FA001" ]; then
  _err "既没有 _bench20 也没有 FA001，系统能起来但没病例可跑"
  MISSING_DATA=1
fi
if [ "$MISSING_DATA" -eq 1 ]; then
  read -r -p "关键数据缺失，仍继续启动？[y/N] " ans
  [ "${ans,,}" = "y" ] || exit 1
fi

# 保证运行时目录存在
mkdir -p logs run data/uploads data/derived
_ok "logs/ run/ data/uploads/ data/derived/ 已创建"

# ---- 3) .env 配置 ----------------------------------------------------
_hdr "3/7  .env 配置"
if [ -f .env ]; then
  _ok ".env 已存在"
else
  if [ -f .env.example ]; then
    cp .env.example .env
    _warn "已从 .env.example 复制到 .env"
    _warn "请立刻编辑 .env，改 LLM_API_BASE / RAG_API_BASE 后重跑本脚本！"
    echo
    grep -E '^(LLM_API_BASE|LLM_MODEL_NAME|RAG_API_BASE|APP_PORT)=' .env 2>/dev/null | sed 's/^/    /'
    exit 1
  else
    _warn ".env 和 .env.example 都不存在；脚本兜底默认值（可能不对）"
  fi
fi

# 读关键 env（source .env 使其在当前 shell 生效）
set -a; source .env 2>/dev/null || true; set +a
LLM_URL="${LLM_API_BASE:-http://10.31.112.47:8000/v1}"
RAG_URL="${RAG_API_BASE:-http://127.0.0.1:18080}"
APP_PORT_LOCAL="${APP_PORT:-8112}"
echo "    LLM_API_BASE = $LLM_URL"
echo "    RAG_API_BASE = $RAG_URL"
echo "    APP_PORT     = $APP_PORT_LOCAL"

# ---- 4) LLM / RAG 服务连通性（可选，超时 2s）---------------------
_hdr "4/7  外部服务探活"
if command -v curl >/dev/null 2>&1; then
  if curl -s -o /dev/null -w '%{http_code}' -m 3 "$LLM_URL/models" 2>/dev/null | grep -qE '^(200|401|403|404)$'; then
    _ok "LLM 服务可达 ($LLM_URL)"
  else
    _warn "LLM 服务不可达/超时 ($LLM_URL) —— 起来也无法生成方案"
  fi
  if curl -s -o /dev/null -w '%{http_code}' -m 3 "$RAG_URL/health" 2>/dev/null | grep -qE '^(200|404|405)$'; then
    _ok "RAG 服务可达 ($RAG_URL)"
  else
    _warn "RAG 服务不可达/超时 ($RAG_URL) —— 若 RAG_ENABLED=true，workflow 会在 rag_query 失败；默认 RAG_ENABLED=false 可跳过"
  fi
else
  _warn "无 curl，跳过服务探活"
fi

# ---- 5) 端口占用 -----------------------------------------------------
_hdr "5/7  端口 $APP_PORT_LOCAL 占用检查"
if ss -ltnp 2>/dev/null | grep -q ":${APP_PORT_LOCAL} "; then
  _warn "端口 $APP_PORT_LOCAL 已被占用，尝试 stop 老进程"
  bash scripts/stop.sh --port "$APP_PORT_LOCAL" 2>&1 | tail -3
  sleep 2
fi
if ss -ltnp 2>/dev/null | grep -q ":${APP_PORT_LOCAL} "; then
  _err "端口仍被占用；请手动 kill 或改 .env 里的 APP_PORT"
  exit 1
fi
_ok "端口 $APP_PORT_LOCAL 空闲"

# ---- 6) 起后端 -------------------------------------------------------
_hdr "6/7  启动后端 (start.sh --daemon)"
bash scripts/start.sh --daemon 2>&1 | tail -8
sleep 6

# ---- 7) 验证 --------------------------------------------------------
_hdr "7/7  验证"
if [ -f run/med-mas.pid ]; then
  _ok "pid: $(cat run/med-mas.pid)"
fi
HTTP=$(curl -sS -o /dev/null -w '%{http_code}' "http://127.0.0.1:${APP_PORT_LOCAL}/healthz" 2>/dev/null)
if [ "$HTTP" = "200" ]; then
  _ok "healthz HTTP 200"
else
  _err "healthz 未 200（got: $HTTP）；看 logs/med-mas.log"
  tail -20 logs/med-mas.log 2>/dev/null
  exit 1
fi

DIST_HASH=$(curl -s "http://127.0.0.1:${APP_PORT_LOCAL}/" | grep -oE 'index-[A-Za-z0-9_-]+\.js' | head -1)
if [ -n "$DIST_HASH" ]; then
  _ok "前端 bundle: $DIST_HASH"
else
  _warn "首页拿不到 dist hash；frontend/dist 是否传对？"
fi

echo
echo "🎉 全部就绪！浏览器打开 http://<本机 IP>:${APP_PORT_LOCAL}/"
echo "   日常热更：bash scripts/start.sh --daemon  |  bash scripts/stop.sh"
