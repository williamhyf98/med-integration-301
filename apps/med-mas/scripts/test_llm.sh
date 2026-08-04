#!/usr/bin/env bash
# ============================================================
# scripts/test_llm.sh — 122B 连通性冒烟测试
# ------------------------------------------------------------
# 用法：
#   ./scripts/test_llm.sh
#   LLM_API_BASE=http://otherhost:8000/v1 ./scripts/test_llm.sh
#
# 输出：
#   - GET  /models        -> 列出可用模型
#   - POST /chat/completions -> 走一次实际推理，回显 20 字节内容
# ============================================================
set -euo pipefail

: "${LLM_API_BASE:=http://10.31.112.47:8000/v1}"
: "${LLM_MODEL_NAME:=Qwen3.5-122B-A10B-stage3-16k-ckpt212}"
: "${LLM_API_KEY:=EMPTY}"
: "${LLM_TEMPERATURE:=0.1}"

echo "==> target: $LLM_API_BASE"
echo "    model : $LLM_MODEL_NAME"
echo

# ---- 1) GET /models --------------------------------------------------
echo "==> GET  ${LLM_API_BASE}/models"
if ! curl -sS -m 10 -H "Authorization: Bearer ${LLM_API_KEY}" \
      "${LLM_API_BASE}/models" | head -c 800; then
  echo
  echo "!!  /models unreachable"
  exit 1
fi
echo
echo

# ---- 2) POST /chat/completions --------------------------------------
echo "==> POST ${LLM_API_BASE}/chat/completions"
BODY=$(cat <<JSON
{
  "model": "${LLM_MODEL_NAME}",
  "temperature": ${LLM_TEMPERATURE},
  "max_tokens": 32,
  "messages": [
    {"role": "system", "content": "You are a healthcheck robot. Reply with 'pong' only."},
    {"role": "user", "content": "ping"}
  ]
}
JSON
)

RESP=$(curl -sS -m 30 -H "Authorization: Bearer ${LLM_API_KEY}" \
      -H "Content-Type: application/json" \
      -X POST \
      -d "$BODY" \
      "${LLM_API_BASE}/chat/completions")

echo "$RESP" | head -c 1200
echo
echo

# 尝试解析出 content 字段
if command -v python >/dev/null 2>&1; then
  echo "==> parsed content:"
  python - <<'PY'
import json, sys
raw = sys.stdin.read()
try:
    data = json.loads(raw)
    print(data.get("choices", [{}])[0].get("message", {}).get("content", "<no content>"))
except Exception as e:
    print("cannot parse JSON:", e)
PY
fi <<EOF
$RESP
EOF

echo
echo "==> LLM connectivity OK"
