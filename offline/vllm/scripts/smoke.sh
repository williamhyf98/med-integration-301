#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/lib.sh"

load_config
ensure_dirs

BASE="http://127.0.0.1:${VLLM_PORT}"
FAIL=0

echo "=== vLLM 冒烟 ==="
if ! http_status "$BASE/v1/models" >/dev/null 2>&1; then
  echo "  ✗ /v1/models 不可达（请先 start）"
  exit 1
fi
echo "  ✓ /v1/models"

"$PYTHON" - <<PY || FAIL=1
import json, urllib.request
url = "${BASE}/v1/chat/completions"
body = json.dumps({
    "model": "${SERVED_MODEL_NAME}",
    "messages": [{"role": "user", "content": "回复一个字：好"}],
    "max_tokens": 8,
    "temperature": 0,
}).encode()
req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
with urllib.request.urlopen(req, timeout=120) as rsp:
    data = json.load(rsp)
text = data["choices"][0]["message"]["content"]
print("  ✓ /v1/chat/completions ->", repr(text[:80]))
PY

if [[ "$FAIL" -eq 0 ]]; then
  echo "冒烟通过。"
else
  echo "冒烟失败。" >&2
  exit 1
fi
