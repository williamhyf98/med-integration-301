#!/usr/bin/env bash

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VLLM_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
RUN_DIR="$VLLM_ROOT/run"
LOG_DIR="$VLLM_ROOT/logs"
PYTHON="$VLLM_ROOT/runtime/python/bin/python"
# 入口脚本多为 #!/usr/bin/env python3，必须用捆绑 python -m，避免落到系统解释器
VLLM_MODULE=( -m vllm.entrypoints.cli.main )

load_config() {
  local config="$VLLM_ROOT/config/config.env"
  if [[ ! -f "$config" ]]; then
    echo "缺少 $config；请复制 config.env.example 并填写 MODEL_PATH 等参数。" >&2
    return 1
  fi
  set -a
  # shellcheck disable=SC1090
  source "$config"
  set +a

  : "${HOST:=0.0.0.0}"
  : "${VLLM_PORT:=8030}"
  : "${MODEL_PATH:?必须填写 MODEL_PATH（目标机本地权重目录）}"
  : "${SERVED_MODEL_NAME:=G9-V-Med}"
  : "${DTYPE:=bfloat16}"
  : "${MAX_MODEL_LEN:=16384}"
  : "${GPU_MEMORY_UTILIZATION:=0.90}"
  : "${TENSOR_PARALLEL_SIZE:=1}"
  : "${TRUST_REMOTE_CODE:=1}"
  : "${ENFORCE_EAGER:=0}"
  : "${MM_PROCESSOR_CACHE_GB:=0}"
  : "${EXTRA_ARGS:=}"
}

ensure_dirs() {
  mkdir -p "$RUN_DIR" "$LOG_DIR"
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
  for _ in {1..40}; do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.5
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -9 "$pid" 2>/dev/null || true
  fi
  rm -f "$pid_file"
  echo "  ✓ 已停止 $name"
}

http_status() {
  "$PYTHON" - <<'PY' "$1"
import sys, urllib.request
url = sys.argv[1]
try:
    with urllib.request.urlopen(url, timeout=5) as rsp:
        print(rsp.status)
        raise SystemExit(0 if 200 <= rsp.status < 300 else 1)
except Exception as exc:
    print(exc, file=sys.stderr)
    raise SystemExit(1)
PY
}

port_is_open() {
  "$PYTHON" - <<'PY' "$1"
import socket, sys
port = int(sys.argv[1])
s = socket.socket()
s.settimeout(0.5)
try:
    s.connect(("127.0.0.1", port))
except OSError:
    raise SystemExit(1)
finally:
    s.close()
raise SystemExit(0)
PY
}

wait_url() {
  local name="$1" url="$2" retries="${3:-120}"
  for ((i=1; i<=retries; i++)); do
    if http_status "$url" >/dev/null 2>&1; then
      echo "  ✓ $name"
      return 0
    fi
    sleep 2
  done
  echo "  ✗ $name 未就绪：$url" >&2
  return 1
}
