#!/usr/bin/env bash
# 一键启动 3D 影像验收所需的两个服务（幂等 + 健康检查 + 日志）：
#   1) M3D 推理服务  : venv envs/m3d, 占 1 张 GPU, 端口 8200
#   2) 轻量主后端    : Med_display, DEMO_SKIP_MODEL_STARTUP=1（零显卡）, 端口 8000,
#                      并把 3D 请求路由到 M3D 服务
# 前端 5177 不在此脚本管理范围（由 npm run dev:rag 单独运行）。
#
# 用法：
#   bash start_m3d_stack.sh           # 幂等启动（已在跑则跳过）
#   FORCE=1 bash start_m3d_stack.sh   # 强制重启（改了代码后用）
#   M3D_GPU=0 bash start_m3d_stack.sh # 指定 M3D 用哪张卡（默认 7）
set -u
unset http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY

ROOT_DIR="/local_data/huojianfan/med-integration-301/apps/dialogue/backend"
M3D_VENV_PY="${M3D_VENV_PY:-/local_data/medical/envs/m3d/bin/python}"
BACKEND_PY="${BACKEND_PY:-/root/miniconda3/envs/Med_display/bin/python3}"
SESSION="${M3D_TMUX_SESSION:-med-3d}"

M3D_GPU="${M3D_GPU:-7}"
M3D_PORT="${M3D_PORT:-8200}"
M3D_DTYPE="${M3D_DTYPE:-float32}"
SERVE_PORT="${SERVE_PORT:-8000}"
FORCE="${FORCE:-0}"
LOG_DIR="${LOG_DIR:-$ROOT_DIR/runtime_logs/m3d}"
M3D_HEALTH_TIMEOUT="${M3D_HEALTH_TIMEOUT:-180}"
BACKEND_HEALTH_TIMEOUT="${BACKEND_HEALTH_TIMEOUT:-60}"

mkdir -p "$LOG_DIR"
TS="$(date +%Y%m%d-%H%M%S)"
M3D_LOG="$LOG_DIR/m3d-service-$TS.log"
BACKEND_LOG="$LOG_DIR/backend-$TS.log"

# --- 前置检查 ---
[ -x "$M3D_VENV_PY" ] || { echo "[FATAL] M3D venv python 不存在: $M3D_VENV_PY"; exit 1; }
[ -f "$ROOT_DIR/m3d_service.py" ] || { echo "[FATAL] 缺少 m3d_service.py"; exit 1; }
ls "$ROOT_DIR"/../M3D-LaMed-Phi-3-4B/*.safetensors >/dev/null 2>&1 || echo "[WARN] 未发现 M3D safetensors 权重，服务可能加载失败"

m3d_ok()     { curl -s -m 3 "http://127.0.0.1:$M3D_PORT/health" 2>/dev/null | grep -q '"ok":true'; }
backend_ok() { [ "$(curl -s -m 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$SERVE_PORT/volume/list" 2>/dev/null)" = "200" ]; }

# --- tmux 会话/窗口 ---
tmux has-session -t "$SESSION" 2>/dev/null || tmux new-session -d -s "$SESSION" -n m3d
for w in m3d backend; do
  tmux select-window -t "$SESSION:$w" 2>/dev/null || tmux new-window -t "$SESSION" -n "$w"
done

# --- 1) M3D 服务 ---
if m3d_ok && [ "$FORCE" != "1" ]; then
  echo "[skip] M3D 服务已在 :$M3D_PORT 运行（FORCE=1 可强制重启）"
else
  echo "[start] M3D 服务 -> GPU $M3D_GPU, 端口 $M3D_PORT, dtype $M3D_DTYPE"
  tmux send-keys -t "$SESSION:m3d" C-c 2>/dev/null || true
  sleep 1
  tmux send-keys -t "$SESSION:m3d" \
    "unset http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY && cd \"$ROOT_DIR\" && CUDA_VISIBLE_DEVICES=$M3D_GPU M3D_PORT=$M3D_PORT M3D_DTYPE=$M3D_DTYPE \"$M3D_VENV_PY\" m3d_service.py 2>&1 | tee \"$M3D_LOG\"" C-m
  for i in $(seq 1 "$M3D_HEALTH_TIMEOUT"); do
    m3d_ok && { echo "[ok] M3D 服务就绪（${i}s）"; break; }
    [ "$i" = "$M3D_HEALTH_TIMEOUT" ] && echo "[TIMEOUT] M3D 服务 ${i}s 未就绪，见日志 $M3D_LOG"
    sleep 1
  done
fi

# --- 2) 轻量主后端（零显卡，路由 3D 到 M3D） ---
if backend_ok && [ "$FORCE" != "1" ]; then
  echo "[skip] 后端已在 :$SERVE_PORT 运行（FORCE=1 可强制重启）"
else
  echo "[start] 轻量后端 -> 端口 $SERVE_PORT, DEMO_SKIP_MODEL_STARTUP=1, M3D_SERVICE_URL=http://127.0.0.1:$M3D_PORT"
  tmux send-keys -t "$SESSION:backend" C-c 2>/dev/null || true
  sleep 2
  tmux send-keys -t "$SESSION:backend" \
    "unset http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY && cd \"$ROOT_DIR\" && DEMO_SKIP_MODEL_STARTUP=1 SERVE_PORT=$SERVE_PORT M3D_SERVICE_URL=http://127.0.0.1:$M3D_PORT \"$BACKEND_PY\" serve_vllm.py 2>&1 | tee \"$BACKEND_LOG\"" C-m
  for i in $(seq 1 "$BACKEND_HEALTH_TIMEOUT"); do
    backend_ok && { echo "[ok] 后端就绪（${i}s）"; break; }
    [ "$i" = "$BACKEND_HEALTH_TIMEOUT" ] && echo "[TIMEOUT] 后端 ${i}s 未就绪，见日志 $BACKEND_LOG"
    sleep 1
  done
fi

# --- 汇总 ---
echo "---- 状态 ----"
echo "M3D  /health : $(curl -s -m 3 "http://127.0.0.1:$M3D_PORT/health" 2>/dev/null || echo '(无响应)')"
echo "后端 /volume/list : $(curl -s -m 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$SERVE_PORT/volume/list" 2>/dev/null)"
echo "tmux: attach 看日志 ->  tmux attach -t $SESSION   （Ctrl-b d 脱离）"
echo "日志: $M3D_LOG ; $BACKEND_LOG"
