#!/usr/bin/env bash
# 一键启动 med-integration-301 全栈：
#   dialogue + med-trauma + med-mas + gateway
# 端口见仓库根 .env（DIALOGUE_* / MED_TRAUMA_* / MED_MAS_* / GATEWAY_PORT）
#
# 用法：
#   bash start-all.sh
#   GATEWAY_PORT=5080 bash start-all.sh    # 覆盖 .env 里的网关端口
#   SKIP_GATEWAY=1 bash start-all.sh       # 只起子系统，不起网关
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
export PATH="/home/huojianfan/.local/node22/bin:/home/huojianfan/miniconda3/bin:${PATH:-}"

# shellcheck disable=SC1091
source "$SCRIPT_DIR/load-model-env.sh"

RUN_DIR="${REPO_ROOT}/run"
mkdir -p "$RUN_DIR"
GATEWAY_PID_FILE="${RUN_DIR}/gateway.pid"
GATEWAY_LOG="${RUN_DIR}/gateway.log"

wait_port() {
  local port="$1" name="$2" retries="${3:-30}"
  local i=0
  while (( i < retries )); do
    if ss -ltn 2>/dev/null | grep -qE ":${port}[[:space:]]"; then
      echo "  ✓ ${name} :${port}"
      return 0
    fi
    sleep 1
    i=$((i + 1))
  done
  echo "  ✗ ${name} :${port} 未就绪（已等 ${retries}s）"
  return 1
}

echo "=========================================="
echo " med-integration-301 一键启动"
echo "=========================================="
echo ""

# 1) dialogue + trauma + med-mas（tmux 后台）
echo "[1/2] 启动子系统（dialogue / med-trauma / med-mas）…"
START_MED_TRAUMA=1 START_MED_MAS=1 bash "$SCRIPT_DIR/start.sh"

echo ""
echo "等待端口就绪…"
ok=0
wait_port "$DIALOGUE_BACKEND_PORT" "dialogue-be" 45 && ok=$((ok + 1)) || true
wait_port "$DIALOGUE_FRONTEND_PORT" "dialogue-fe" 45 && ok=$((ok + 1)) || true
wait_port "$MED_TRAUMA_API_PORT" "trauma-be" 45 && ok=$((ok + 1)) || true
wait_port "$MED_TRAUMA_FRONTEND_PORT" "trauma-fe" 45 && ok=$((ok + 1)) || true
wait_port "$MED_MAS_API_PORT" "med-mas-be" 45 && ok=$((ok + 1)) || true
wait_port "$MED_MAS_FRONTEND_PORT" "med-mas-fe" 45 && ok=$((ok + 1)) || true
echo "  子系统就绪 ${ok}/6"

# 2) 统一网关
if [[ "${SKIP_GATEWAY:-0}" == "1" ]]; then
  echo ""
  echo "[2/2] SKIP_GATEWAY=1 → 跳过网关"
else
  echo ""
  echo "[2/2] 启动统一网关…"

  NODE="$(command -v node || true)"
  if [[ -z "$NODE" ]]; then
    echo "  ✗ 未找到 node，无法起网关。子系统已启动。"
    echo "    安装 Node 后可单独：bash ${REPO_ROOT}/start-gateway.sh"
  else
    # 默认端口：显式 GATEWAY_PORT > 已在跑的网关 > 非 root 用 4080 > root 用 80
    if [[ -n "${GATEWAY_PORT:-}" ]]; then
      PORT="$GATEWAY_PORT"
    elif pgrep -f "$REPO_ROOT/shared/gateway/server.mjs" >/dev/null 2>&1; then
      if ss -ltn 2>/dev/null | grep -qE ':4080[[:space:]]'; then
        PORT=4080
      elif ss -ltn 2>/dev/null | grep -qE ':80[[:space:]]'; then
        PORT=80
      else
        PORT=4080
      fi
      echo "  检测到已有网关进程，复用 :${PORT}"
    elif [[ "$(id -u)" -eq 0 ]]; then
      PORT=80
    else
      PORT=4080
      echo "  非 root，默认 GATEWAY_PORT=4080（需要 :80 请: sudo GATEWAY_PORT=80 bash start-all.sh）"
    fi

    # 已在目标端口监听则复用
    if ss -ltn 2>/dev/null | grep -qE ":${PORT}[[:space:]]"; then
      echo "  ✓ 网关已在 :${PORT} 监听，跳过重启"
      # 记下实际 pid（若能匹配到我们的 server.mjs）
      gpid="$(pgrep -f "$REPO_ROOT/shared/gateway/server.mjs" | head -1 || true)"
      [[ -n "${gpid:-}" ]] && echo "$gpid" >"$GATEWAY_PID_FILE"
    else
      # 清掉旧 pid（仅当我们自己的残留）
      if [[ -f "$GATEWAY_PID_FILE" ]]; then
        old="$(cat "$GATEWAY_PID_FILE" 2>/dev/null || true)"
        if [[ -n "$old" ]] && kill -0 "$old" 2>/dev/null; then
          kill "$old" 2>/dev/null || true
          sleep 1
        fi
        rm -f "$GATEWAY_PID_FILE"
      fi

      : >"$GATEWAY_LOG"
      export GATEWAY_PORT="$PORT"
      nohup "$NODE" "$REPO_ROOT/shared/gateway/server.mjs" >>"$GATEWAY_LOG" 2>&1 &
      echo $! >"$GATEWAY_PID_FILE"
      sleep 1

      if kill -0 "$(cat "$GATEWAY_PID_FILE")" 2>/dev/null \
        && ss -ltn 2>/dev/null | grep -qE ":${PORT}[[:space:]]"; then
        echo "  ✓ 网关已启动 :${PORT}  (pid $(cat "$GATEWAY_PID_FILE"), log $GATEWAY_LOG)"
      else
        # :80 失败时自动再试 4080
        if [[ "$PORT" = "80" ]]; then
          echo "  :80 启动失败，自动回落 :4080…"
          tail -5 "$GATEWAY_LOG" 2>/dev/null || true
          PORT=4080
          export GATEWAY_PORT="$PORT"
          if ss -ltn 2>/dev/null | grep -qE ':4080[[:space:]]'; then
            echo "  ✓ :4080 已有监听，复用"
            gpid="$(pgrep -f "$REPO_ROOT/shared/gateway/server.mjs" | head -1 || true)"
            [[ -n "${gpid:-}" ]] && echo "$gpid" >"$GATEWAY_PID_FILE"
          else
            nohup "$NODE" "$REPO_ROOT/shared/gateway/server.mjs" >>"$GATEWAY_LOG" 2>&1 &
            echo $! >"$GATEWAY_PID_FILE"
            sleep 1
            if kill -0 "$(cat "$GATEWAY_PID_FILE")" 2>/dev/null \
              && ss -ltn 2>/dev/null | grep -qE ':4080[[:space:]]'; then
              echo "  ✓ 网关已启动 :4080  (pid $(cat "$GATEWAY_PID_FILE"))"
            else
              echo "  ✗ 网关启动失败，见 $GATEWAY_LOG"
              cat "$GATEWAY_LOG" 2>/dev/null || true
            fi
          fi
        else
          echo "  ✗ 网关启动失败，见 $GATEWAY_LOG"
          cat "$GATEWAY_LOG" 2>/dev/null || true
        fi
      fi
    fi

    export GATEWAY_PORT="$PORT"
  fi
fi

# 摘要用本次实际选定的网关端口
GW_PORT="${GATEWAY_PORT:-4080}"
HOST_HINT="${HOST_HINT:-127.0.0.1}"

echo ""
echo "=========================================="
echo " 启动完成"
echo "=========================================="
echo "统一入口（推荐）："
echo "  http://${HOST_HINT}:${GW_PORT}/dialogue/"
echo "  http://${HOST_HINT}:${GW_PORT}/med-trauma/"
echo "  http://${HOST_HINT}:${GW_PORT}/med-mas/"
echo ""
echo "直连端口："
echo "  dialogue  FE :${DIALOGUE_FRONTEND_PORT}  BE :${DIALOGUE_BACKEND_PORT}"
echo "  trauma    FE :${MED_TRAUMA_FRONTEND_PORT}  BE :${MED_TRAUMA_API_PORT}"
echo "  med-mas   FE :${MED_MAS_FRONTEND_PORT}  BE :${MED_MAS_API_PORT}"
echo "  gateway       :${GW_PORT}"
echo ""
echo "停止全栈： bash ${REPO_ROOT}/stop-all.sh"
echo "tmux：     tmux ls   # med-display-backend / med-trauma / med-mas"
echo "=========================================="
