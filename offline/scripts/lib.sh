#!/usr/bin/env bash

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OFFLINE_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
RUN_DIR="$OFFLINE_ROOT/run"
LOG_DIR="$OFFLINE_ROOT/logs"
DATA_DIR="$OFFLINE_ROOT/data"
NODE="$OFFLINE_ROOT/runtime/node/bin/node"
PYTHON="$OFFLINE_ROOT/runtime/python/bin/python"

load_config() {
  local config="$OFFLINE_ROOT/config/config.env"
  if [[ ! -f "$config" ]]; then
    echo "缺少 $config；请复制 config.env.example 并填写目标机参数。" >&2
    return 1
  fi
  set -a
  # shellcheck disable=SC1090
  source "$config"
  set +a

  : "${GATEWAY_PORT:=3080}"
  : "${DIALOGUE_PORT:=8010}"
  : "${TRAUMA_PORT:=8011}"
  : "${LLM_API_BASE:?必须填写 LLM_API_BASE}"
  : "${LLM_MODEL_ID:?必须填写 LLM_MODEL_ID}"
  : "${LLM_DISPLAY_NAME:=$LLM_MODEL_ID}"
  : "${LLM_API_KEY:=EMPTY}"
  : "${TRAUMA_MAX_TOKENS:=7000}"
  : "${TRAUMA_TIMEOUT:=600}"
  : "${ENABLE_THINKING:=0}"
  : "${WAR_TRAUMA_EMB_BASE:=http://127.0.0.1:65507/v1}"
  : "${WAR_TRAUMA_EMB_MODEL:=qwen3-vl-embedding}"
  : "${WAR_TRAUMA_TOP_K:=3}"
  : "${WAR_TRAUMA_MIN_SCORE:=0.75}"
  # 默认用包内相对路径；config.env 可覆盖
  : "${WAR_TRAUMA_RAG_DIR:=$DATA_DIR/rag}"
}

ensure_dirs() {
  mkdir -p "$RUN_DIR" "$LOG_DIR" \
    "$DATA_DIR/dialogue/attachments" "$DATA_DIR/dialogue/runtime_logs"
}

pid_alive() {
  local pid_file="$1" pid
  [[ -f "$pid_file" ]] || return 1
  pid="$(<"$pid_file")"
  [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null
}

stop_pid_file() {
  local name="$1" pid_file="$2" pid
  if ! pid_alive "$pid_file"; then
    rm -f "$pid_file"
    echo "  - $name 未运行"
    return 0
  fi
  pid="$(<"$pid_file")"
  kill "$pid" 2>/dev/null || true
  for _ in {1..20}; do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.25
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -9 "$pid" 2>/dev/null || true
  fi
  rm -f "$pid_file"
  echo "  ✓ 已停止 $name"
}

http_status() {
  "$NODE" -e "
    const u=process.argv[1];
    fetch(u,{signal:AbortSignal.timeout(5000)})
      .then(r=>{console.log(r.status);process.exit(r.ok?0:1)})
      .catch(e=>{console.error(e.message);process.exit(1)});
  " "$1"
}

port_is_open() {
  "$NODE" -e "
    const net=require('node:net');
    const s=net.connect({host:'127.0.0.1',port:Number(process.argv[1])});
    s.setTimeout(500);
    s.on('connect',()=>{s.destroy();process.exit(0)});
    s.on('timeout',()=>{s.destroy();process.exit(1)});
    s.on('error',()=>process.exit(1));
  " "$1" >/dev/null 2>&1
}

wait_url() {
  local name="$1" url="$2" retries="${3:-60}"
  for ((i=1; i<=retries; i++)); do
    if http_status "$url" >/dev/null 2>&1; then
      echo "  ✓ $name"
      return 0
    fi
    sleep 1
  done
  echo "  ✗ $name 未就绪：$url" >&2
  return 1
}
