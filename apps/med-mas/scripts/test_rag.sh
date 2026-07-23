#!/usr/bin/env bash
# ============================================================
# scripts/test_rag.sh — MedRAS / UltraRAG 连通性冒烟测试
# ------------------------------------------------------------
# 团队实测的 MedRAS 真实契约（当前默认）：
#   POST <base>/retrieve
#   {"query": str, "top_k": int, "max_chars_per_chunk": int}
# 期望响应含 results 数组，元素含 chunk_id / text / title /
# data_layer / retrieval_blocked_by_assets / evidence_ids。
#
# 用法：
#   ./scripts/test_rag.sh
#   RAG_API_BASE=http://<host>:<port> ./scripts/test_rag.sh
#
# 判定规则：
#   - HTTP 200 + 响应体为合法 JSON 且顶层含
#     results / ret_psg / items / hits / evidence 之一（且是数组）→ OK
#   - 其他情况一律判为 FAIL 并以非零退出，便于 preflight 感知
# ============================================================
set -uo pipefail

: "${RAG_API_BASE:=http://127.0.0.1:18080}"
: "${RAG_RETRIEVE_PATH:=/retrieve}"
: "${RAG_MAX_CHARS_PER_CHUNK:=300}"

TARGET="${RAG_API_BASE}${RAG_RETRIEVE_PATH}"
echo "==> target: ${TARGET}"

# MedRAS 团队实测契约请求体
BODY="{\"query\":\"心力衰竭 利尿剂 使用指南\",\"top_k\":3,\"max_chars_per_chunk\":${RAG_MAX_CHARS_PER_CHUNK}}"

# -w 拿到 status；-o 把 body 分开输出到临时文件
BODY_FILE="$(mktemp)"
trap 'rm -f "$BODY_FILE"' EXIT

HTTP_CODE=$(curl -sS -m 15 \
      -o "$BODY_FILE" \
      -w '%{http_code}' \
      -H "Content-Type: application/json" \
      -X POST \
      -d "$BODY" \
      "${TARGET}" || echo "000")

echo "==> HTTP status: ${HTTP_CODE}"
echo "==> response body head:"
head -c 2000 "$BODY_FILE"
echo

if [[ "${HTTP_CODE}" != "200" ]]; then
  echo
  echo "!!  RAG returned non-200 (${HTTP_CODE})."
  echo "    Common causes:"
  echo "    - endpoint path 不对（当前用 ${RAG_RETRIEVE_PATH}；MedRAS 真实契约是 /retrieve）"
  echo "    - 服务未启动或端口错误（当前 ${RAG_API_BASE}）"
  echo "    - 请求体契约不对（MedRAS: query/top_k/max_chars_per_chunk；UltraRAG: query_list/top_k/query_instruction）"
  echo "    - 请与 RAG 同事确认真实的 URL 与请求契约"
  exit 1
fi

# 简单结构探测
if command -v python >/dev/null 2>&1; then
  python - "$BODY_FILE" <<'PY'
import json, sys
path = sys.argv[1]
try:
    data = json.load(open(path, encoding="utf-8"))
except Exception as e:
    print(f"!!  response is not valid JSON: {e}")
    sys.exit(2)
if not isinstance(data, dict):
    print(f"!!  response is not a JSON object (got {type(data).__name__})")
    sys.exit(2)
# MedRAS 优先：results 数组含 chunk_id
results = data.get("results")
if isinstance(results, list) and results and isinstance(results[0], dict):
    first = results[0]
    if any(k in first for k in ("chunk_id", "data_layer", "retrieval_blocked_by_assets", "evidence_ids")):
        print(f"==> MedRAS results detected: {len(results)} chunks; keys={sorted(first.keys())}")
        sys.exit(0)
    # 兼容自定义
    print(f"==> generic results array with {len(results)} items")
    sys.exit(0)
# UltraRAG 兼容
if "ret_psg" in data:
    val = data["ret_psg"]
    if isinstance(val, list):
        if val and isinstance(val[0], list):
            n = sum(len(b) for b in val if isinstance(b, list))
        else:
            n = len(val)
        print(f"==> UltraRAG ret_psg detected: {n} passage(s)")
        sys.exit(0)
    print(f"!!  ret_psg is not a list (got {type(val).__name__})")
    sys.exit(2)
# 兼容其他数组
for key in ("items", "hits", "data", "evidence"):
    if key in data and isinstance(data[key], list):
        print(f"==> retrieval array under key {key!r} with {len(data[key])} items")
        sys.exit(0)
print(f"!!  response has no results / ret_psg / items / ...; top keys: {list(data.keys())}")
sys.exit(2)
PY
  RC=$?
  if [[ $RC -ne 0 ]]; then
    exit $RC
  fi
fi

echo "==> RAG connectivity OK"
