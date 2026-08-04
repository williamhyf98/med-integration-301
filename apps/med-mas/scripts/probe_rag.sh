#!/usr/bin/env bash
# ============================================================
# scripts/probe_rag.sh — 快速探测 MedRAS / UltraRAG 部署位置
# ------------------------------------------------------------
# 当你不确定 RAG 服务到底在哪个端口/路径时，这个脚本会：
#   1. 从命令行/环境变量拿到候选 host:port 列表
#   2. 对每个 host:port 依次尝试两种真实契约：
#      - MedRAS: POST /retrieve  {query, top_k, max_chars_per_chunk}
#      - UltraRAG: POST /search  {query_list, top_k, query_instruction}
#   3. 打印命中情况，帮你定位正确的 base_url
#
# 用法：
#   ./scripts/probe_rag.sh                         # 扫默认几个端口
#   ./scripts/probe_rag.sh 127.0.0.1:18080 127.0.0.1:65507
#   PROBE_HOSTS="127.0.0.1:18080 127.0.0.1:65507" ./scripts/probe_rag.sh
# ============================================================
set -uo pipefail

# 允许命令行传候选，否则用 PROBE_HOSTS 或一份默认清单
if [[ $# -gt 0 ]]; then
  HOSTS=("$@")
elif [[ -n "${PROBE_HOSTS:-}" ]]; then
  # shellcheck disable=SC2206
  HOSTS=(${PROBE_HOSTS})
else
  HOSTS=(
    "127.0.0.1:18080"
    "127.0.0.1:8000"
    "127.0.0.1:8001"
    "127.0.0.1:8080"
    "127.0.0.1:8100"
    "127.0.0.1:5050"
  )
fi

PREFIXES=("" "/v1")

# 契约候选：(path, body)
CONTRACT_MEDRAS_PATH="/retrieve"
CONTRACT_MEDRAS_BODY='{"query":"心力衰竭","top_k":1,"max_chars_per_chunk":300}'

CONTRACT_ULTRARAG_PATH="/search"
CONTRACT_ULTRARAG_BODY='{"query_list":["心力衰竭"],"top_k":1,"query_instruction":""}'

CONTRACT_FALLBACK_PATHS=("/query" "/api/search" "/api/retrieve")
CONTRACT_FALLBACK_BODY='{"query":"心力衰竭","top_k":1}'

echo "==> probing ${#HOSTS[@]} host(s), ${#PREFIXES[@]} prefix(es)"
echo

try_url() {
  local url="$1"
  local body="$2"
  local body_file
  body_file="$(mktemp)"
  local status
  status=$(curl -sS -m 5 \
          -o "$body_file" \
          -w '%{http_code}' \
          -H "Content-Type: application/json" \
          -X POST \
          -d "$body" \
          "$url" 2>/dev/null || echo "conn-err")

  if [[ "$status" == "200" ]]; then
    local parse_out
    parse_out=$(python - "$body_file" <<'PY' 2>/dev/null
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    print("bad-json"); sys.exit(0)
if not isinstance(d, dict):
    print("not-dict"); sys.exit(0)
# MedRAS: results 数组含 chunk_id / data_layer 等
results = d.get("results")
if isinstance(results, list) and results and isinstance(results[0], dict):
    first = results[0]
    if any(k in first for k in ("chunk_id", "data_layer", "retrieval_blocked_by_assets", "evidence_ids")):
        print(f"MedRAS results hit={len(results)}")
        sys.exit(0)
if "ret_psg" in d:
    v = d["ret_psg"]
    if isinstance(v, list):
        n = sum(len(b) for b in v if isinstance(b, list)) if v and isinstance(v[0], list) else len(v)
        print(f"UltraRAG ret_psg hit={n}")
        sys.exit(0)
for k in ("results", "items", "hits", "data", "evidence"):
    if k in d and isinstance(d[k], list):
        print(f"{k} hit={len(d[k])}")
        sys.exit(0)
print(f"unknown-shape keys={list(d.keys())[:5]}")
PY
)
    printf '  \033[0;32m[200]\033[0m %-52s  %s\n' "$url" "$parse_out"
  elif [[ "$status" == "404" ]]; then
    local detail
    detail=$(python - "$body_file" <<'PY' 2>/dev/null
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    print(str(d)[:80])
except Exception:
    print(open(sys.argv[1]).read()[:80])
PY
)
    printf '  \033[2m[404]\033[0m %-52s  %s\n' "$url" "$detail"
  elif [[ "$status" == "conn-err" ]]; then
    printf '  \033[2m[connect refused]\033[0m %s\n' "$url"
  else
    printf '  \033[0;33m[%s]\033[0m %-52s\n' "$status" "$url"
  fi
  rm -f "$body_file"
}

for host in "${HOSTS[@]}"; do
  for prefix in "${PREFIXES[@]}"; do
    try_url "http://${host}${prefix}${CONTRACT_MEDRAS_PATH}"   "${CONTRACT_MEDRAS_BODY}"
    try_url "http://${host}${prefix}${CONTRACT_ULTRARAG_PATH}" "${CONTRACT_ULTRARAG_BODY}"
    for p in "${CONTRACT_FALLBACK_PATHS[@]}"; do
      try_url "http://${host}${prefix}${p}" "${CONTRACT_FALLBACK_BODY}"
    done
  done
done

echo
echo "==> done. Look for [200] with 'MedRAS results' or 'UltraRAG ret_psg'."
echo "    对应 .env："
echo "        # MedRAS："
echo "        RAG_API_BASE=http://<host>:<port>"
echo "        RAG_RETRIEVE_PATH=/retrieve"
echo "        RAG_REQUEST_STYLE=medras"
echo "        # UltraRAG："
echo "        RAG_API_BASE=http://<host>:<port>/v1"
echo "        RAG_RETRIEVE_PATH=/search"
echo "        RAG_REQUEST_STYLE=ultrarag"