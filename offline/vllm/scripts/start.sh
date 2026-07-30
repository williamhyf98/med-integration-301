#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/lib.sh"

load_config
ensure_dirs

bash "$SCRIPT_DIR/bootstrap-runtime.sh"

if [[ ! -x "$PYTHON" ]]; then
  echo "找不到 Python：$PYTHON（请先解压 runtime/python-runtime.tar.gz）" >&2
  exit 1
fi
if ! "$PYTHON" -c "import vllm" >/dev/null 2>&1; then
  echo "捆绑 Python 无法 import vllm：$PYTHON" >&2
  exit 1
fi
if [[ ! -d "$MODEL_PATH" ]]; then
  echo "MODEL_PATH 不存在：$MODEL_PATH" >&2
  exit 1
fi

PID_FILE="$RUN_DIR/vllm.pid"
LOG_FILE="$LOG_DIR/vllm.log"

if pid_alive "$PID_FILE"; then
  echo "vLLM 已在运行 (pid=$(<"$PID_FILE"))"
  exit 0
fi

if port_is_open "$VLLM_PORT"; then
  echo "端口 $VLLM_PORT 已被占用，请先 stop 或改 VLLM_PORT。" >&2
  exit 1
fi

export TZ="${TZ:-Asia/Shanghai}"
export PYTHONUNBUFFERED=1
if [[ -n "${CUDA_VISIBLE_DEVICES:-}" ]]; then
  export CUDA_VISIBLE_DEVICES
fi

ARGS=(
  serve "$MODEL_PATH"
  --host "$HOST"
  --port "$VLLM_PORT"
  --served-model-name "$SERVED_MODEL_NAME"
  --dtype "$DTYPE"
  --max-model-len "$MAX_MODEL_LEN"
  --gpu-memory-utilization "$GPU_MEMORY_UTILIZATION"
  --tensor-parallel-size "$TENSOR_PARALLEL_SIZE"
  --mm-processor-cache-gb "$MM_PROCESSOR_CACHE_GB"
)

if [[ "$TRUST_REMOTE_CODE" == "1" ]]; then
  ARGS+=(--trust-remote-code)
fi
if [[ "$ENFORCE_EAGER" == "1" ]]; then
  ARGS+=(--enforce-eager)
fi

# shellcheck disable=SC2206
if [[ -n "${EXTRA_ARGS// }" ]]; then
  EXTRA_ARR=($EXTRA_ARGS)
  ARGS+=("${EXTRA_ARR[@]}")
fi

echo "启动 vLLM：$SERVED_MODEL_NAME @ :$VLLM_PORT"
echo "  MODEL_PATH=$MODEL_PATH"
nohup "$PYTHON" "${VLLM_MODULE[@]}" "${ARGS[@]}" >"$LOG_FILE" 2>&1 &
echo $! >"$PID_FILE"

if wait_url "vLLM /v1/models" "http://127.0.0.1:${VLLM_PORT}/v1/models" 180; then
  echo "vLLM 已就绪。日志：$LOG_FILE"
else
  echo "启动超时，请查看：$LOG_FILE" >&2
  exit 1
fi
