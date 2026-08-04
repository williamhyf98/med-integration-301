#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
bash "$SCRIPT_DIR/bootstrap-runtime.sh"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/lib.sh"
load_config
ensure_dirs

for pair in "gateway:$GATEWAY_PORT" "dialogue:$DIALOGUE_PORT" "trauma:$TRAUMA_PORT"; do
  name="${pair%%:*}"
  port="${pair##*:}"
  pid_file="$RUN_DIR/$name.pid"
  if port_is_open "$port" && ! pid_alive "$pid_file"; then
    echo "端口 $port 已被 offline 目录外的进程占用；请先停止冲突服务。" >&2
    exit 1
  fi
done

if [[ ! -f "$WAR_TRAUMA_RAG_DIR/output/corpus/war_trauma_books_chunks.jsonl" ]]; then
  echo "缺少 RAG corpus：$WAR_TRAUMA_RAG_DIR/output/corpus/war_trauma_books_chunks.jsonl" >&2
  exit 1
fi
if [[ ! -f "$WAR_TRAUMA_RAG_DIR/embedding/war_trauma_books_embedding.npy" ]]; then
  echo "缺少 RAG embedding：$WAR_TRAUMA_RAG_DIR/embedding/war_trauma_books_embedding.npy" >&2
  exit 1
fi

echo "检查 27B vLLM：$LLM_API_BASE/models"
if [[ "${SKIP_LLM_CHECK:-0}" == "1" ]]; then
  echo "  ⚠ 已设置 SKIP_LLM_CHECK=1，跳过模型连通性检查（页面可开，推理可能失败）"
else
  "$NODE" -e "
    const base=process.argv[1].replace(/\/$/,'');
    const expected=process.argv[2];
    fetch(base+'/models',{signal:AbortSignal.timeout(10000)})
      .then(r=>r.ok?r.json():Promise.reject(new Error('HTTP '+r.status)))
      .then(d=>{
        const ids=(d.data||[]).map(x=>x.id);
        if(!ids.includes(expected)) throw new Error('model id 不匹配：'+ids.join(', '));
        console.log('  ✓ model id = '+expected);
      })
      .catch(e=>{console.error('  ✗ '+e.message);process.exit(1)});
  " "$LLM_API_BASE" "$LLM_MODEL_ID"
fi

echo "检查 RAG embedding：$WAR_TRAUMA_EMB_BASE/models"
if [[ "${SKIP_RAG_CHECK:-0}" == "1" ]]; then
  echo "  ⚠ 已设置 SKIP_RAG_CHECK=1，跳过 embedding 连通性检查（RAG 检索可能失败）"
else
  "$NODE" -e "
    const base=process.argv[1].replace(/\/$/,'');
    const expected=process.argv[2];
    fetch(base+'/models',{signal:AbortSignal.timeout(10000)})
      .then(r=>r.ok?r.json():Promise.reject(new Error('HTTP '+r.status)))
      .then(d=>{
        const ids=(d.data||[]).map(x=>x.id);
        if(expected && !ids.includes(expected)) {
          console.warn('  ⚠ embedding model id 未命中期望 '+expected+'，实际：'+ids.join(', '));
        } else {
          console.log('  ✓ embedding 可达'+(expected?(' / '+expected):''));
        }
      })
      .catch(e=>{console.error('  ✗ '+e.message);process.exit(1)});
  " "$WAR_TRAUMA_EMB_BASE" "$WAR_TRAUMA_EMB_MODEL"
fi

if ! pid_alive "$RUN_DIR/dialogue.pid"; then
  echo "启动 dialogue backend :$DIALOGUE_PORT"
  (
    cd "$OFFLINE_ROOT/app/dialogue-backend"
    exec env \
      SERVE_PORT="$DIALOGUE_PORT" \
      DB_FILE="$DATA_DIR/dialogue/chat_history.db" \
      RUNTIME_LOG_DIR="$DATA_DIR/dialogue/runtime_logs" \
      DIALOGUE_ATTACHMENT_ROOT="$DATA_DIR/dialogue/attachments" \
      DIALOGUE_MODEL_NAME="$LLM_DISPLAY_NAME" \
      DIALOGUE_MODEL_API_BASE="$LLM_API_BASE" \
      DIALOGUE_MODEL_ID="$LLM_MODEL_ID" \
      DEMO_DEFAULT_MODEL="$LLM_DISPLAY_NAME" \
      DEMO_SKIP_MODEL_STARTUP=1 \
      VLLM_API_KEY="$LLM_API_KEY" \
      WAR_TRAUMA_RAG_DIR="$WAR_TRAUMA_RAG_DIR" \
      WAR_TRAUMA_EMB_BASE="$WAR_TRAUMA_EMB_BASE" \
      WAR_TRAUMA_EMB_MODEL="$WAR_TRAUMA_EMB_MODEL" \
      WAR_TRAUMA_TOP_K="$WAR_TRAUMA_TOP_K" \
      WAR_TRAUMA_MIN_SCORE="$WAR_TRAUMA_MIN_SCORE" \
      "$PYTHON" serve_vllm.py
  ) >>"$LOG_DIR/dialogue.log" 2>&1 &
  echo $! >"$RUN_DIR/dialogue.pid"
fi

if ! pid_alive "$RUN_DIR/trauma.pid"; then
  echo "启动 med-trauma backend :$TRAUMA_PORT"
  (
    cd "$OFFLINE_ROOT/app/trauma-backend"
    exec env \
      PYTHONPATH="$OFFLINE_ROOT/shared/python${PYTHONPATH:+:$PYTHONPATH}" \
      API_PORT="$TRAUMA_PORT" \
      DIALOGUE_MODEL_NAME="$LLM_DISPLAY_NAME" \
      DIALOGUE_MODEL_API_BASE="$LLM_API_BASE" \
      DIALOGUE_MODEL_ID="$LLM_MODEL_ID" \
      DIALOGUE_MODEL_REGISTRY_FILE="$OFFLINE_ROOT/app/dialogue-backend/runtime_model_registry.json" \
      VLLM_API_KEY="$LLM_API_KEY" \
      VLLM_G9V_BASE_URL="$LLM_API_BASE" \
      VLLM_G9V_API_KEY="$LLM_API_KEY" \
      VLLM_G9V_MODEL="$LLM_MODEL_ID" \
      VLLM_G9V_MAX_TOKENS="$TRAUMA_MAX_TOKENS" \
      VLLM_G9V_TIMEOUT="$TRAUMA_TIMEOUT" \
      VLLM_G9V_ENABLE_THINKING="$ENABLE_THINKING" \
      "$PYTHON" -m uvicorn main:app --host 127.0.0.1 --port "$TRAUMA_PORT" --workers 1
  ) >>"$LOG_DIR/trauma.log" 2>&1 &
  echo $! >"$RUN_DIR/trauma.pid"
fi

if ! pid_alive "$RUN_DIR/gateway.pid"; then
  echo "启动 gateway :$GATEWAY_PORT"
  (
    cd "$OFFLINE_ROOT"
    exec env \
      GATEWAY_PORT="$GATEWAY_PORT" \
      DIALOGUE_BE="127.0.0.1:$DIALOGUE_PORT" \
      TRAUMA_BE="127.0.0.1:$TRAUMA_PORT" \
      "$NODE" gateway/gateway.mjs
  ) >>"$LOG_DIR/gateway.log" 2>&1 &
  echo $! >"$RUN_DIR/gateway.pid"
fi

echo "等待服务就绪..."
failed=0
wait_url "dialogue backend" "http://127.0.0.1:$DIALOGUE_PORT/models" 60 || failed=1
wait_url "trauma backend" "http://127.0.0.1:$TRAUMA_PORT/health" 60 || failed=1
wait_url "dialogue page" "http://127.0.0.1:$GATEWAY_PORT/dialogue/" 20 || failed=1
wait_url "med-trauma page" "http://127.0.0.1:$GATEWAY_PORT/med-trauma/" 20 || failed=1

if (( failed )); then
  echo "启动未全部成功，请查看 $LOG_DIR/*.log" >&2
  exit 1
fi

echo ""
echo "启动完成："
echo "  http://127.0.0.1:$GATEWAY_PORT/dialogue/"
echo "  http://127.0.0.1:$GATEWAY_PORT/med-trauma/"
echo "  RAG 语料：$WAR_TRAUMA_RAG_DIR"
echo "  RAG embedding：$WAR_TRAUMA_EMB_BASE ($WAR_TRAUMA_EMB_MODEL)"
