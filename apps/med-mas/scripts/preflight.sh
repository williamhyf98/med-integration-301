#!/usr/bin/env bash
# ============================================================
# scripts/preflight.sh — 服务器部署后一键巡检
# ------------------------------------------------------------
# 用法：
#   ./scripts/preflight.sh                # 只做本地能自证的 6 步
#   ./scripts/preflight.sh --full         # 附加 LLM + RAG 连通性
#   ./scripts/preflight.sh --llm-only     # 本地开发场景：--llm live --rag mock
#                                          （vLLM 公网可达、RAG 只有服务器可达）
#   ./scripts/preflight.sh --live-e2e     # 附加 --llm live --rag live 端到端
#                                          （若 RAG 未通，本步会 FAIL；请配合 --llm-only）
#
# 输出：绿色 ✓ 通过 / 黄色 ! 警告 / 红色 ✗ 失败；末尾汇总。
# 任何 ✗ 都会以非 0 状态码退出（可直接放到 CI）。
# ============================================================
set -uo pipefail

SCRIPT_DIR="$( cd -- "$( dirname -- "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )"
PROJECT_ROOT="$( cd -- "$SCRIPT_DIR/.." &> /dev/null && pwd )"
cd "$PROJECT_ROOT"

FULL=0
LIVE_E2E=0
LLM_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --full) FULL=1 ;;
    --live-e2e) LIVE_E2E=1 ;;
    --llm-only) LLM_ONLY=1 ;;
    -h|--help) grep -E '^# ' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown arg: $arg"; exit 2 ;;
  esac
done

# --- 颜色 --------------------------------------------------------------
if [[ -t 1 ]]; then
  C_RED=$'\033[0;31m'; C_GREEN=$'\033[0;32m'; C_YELLOW=$'\033[0;33m'
  C_BOLD=$'\033[1m';   C_DIM=$'\033[2m';      C_RESET=$'\033[0m'
else
  C_RED=''; C_GREEN=''; C_YELLOW=''; C_BOLD=''; C_DIM=''; C_RESET=''
fi

# --- 计数 --------------------------------------------------------------
RESULTS=()
N_PASS=0; N_FAIL=0; N_WARN=0

_pass() { RESULTS+=("${C_GREEN}✓${C_RESET}  $1"); N_PASS=$((N_PASS+1)); }
_fail() { RESULTS+=("${C_RED}✗${C_RESET}  $1  ${C_DIM}($2)${C_RESET}"); N_FAIL=$((N_FAIL+1)); }
_warn() { RESULTS+=("${C_YELLOW}!${C_RESET}  $1  ${C_DIM}($2)${C_RESET}"); N_WARN=$((N_WARN+1)); }

_step() {
  local label="$1"; shift
  local cmd_summary="$1"; shift
  echo
  echo "==> ${C_BOLD}${label}${C_RESET}"
  local out
  if out="$("$@" 2>&1)"; then
    echo "$out" | sed 's/^/    /'
    _pass "$label"
  else
    echo "$out" | sed 's/^/    /'
    _fail "$label" "$cmd_summary"
  fi
}

# ------------------------------------------------------------
# _run_e2e_step: 跑一次 run_from_data.py，然后**真的解析产出 JSON**
# 判断 workflow 是否成功。避免"进程 exit 0 但业务 failed"的假 OK。
#
# 参数: label, out_json_path, expect_status, run_args...
# expect_status: done | needs_human | any
# ------------------------------------------------------------
_run_e2e_step() {
  local label="$1"; shift
  local out_json="$1"; shift
  local expect_status="$1"; shift
  # 剩余的 $@ 是传给 run_from_data.py 的参数

  echo
  echo "==> ${C_BOLD}${label}${C_RESET}"

  # 先跑
  local run_out
  local run_rc
  run_out="$(python scripts/run_from_data.py "$@" \
              --data-dir data/FA001/110000_01_01_0001 \
              --out "$out_json" \
              --log-format human 2>&1)"
  run_rc=$?
  echo "$run_out" | tail -40 | sed 's/^/    /'

  if [[ $run_rc -ne 0 ]]; then
    _fail "$label" "run_from_data 进程失败 rc=$run_rc"
    return 1
  fi

  # 断言产出的 workflow status
  local assert_out
  assert_out="$(python - "$out_json" "$expect_status" <<'PY'
import json, sys
path, expect = sys.argv[1], sys.argv[2]
try:
    data = json.load(open(path, encoding="utf-8"))
except Exception as e:
    print(f"CANNOT_LOAD_JSON: {e}")
    sys.exit(3)
sm = data.get("summary", {})
status = sm.get("status")
n_features = sm.get("n_features", 0)
print(f"  status              = {status}")
print(f"  scribe_iterations   = {sm.get('scribe_iterations')}")
print(f"  critique_iterations = {sm.get('critique_iterations')}")
print(f"  n_features          = {n_features}")
print(f"  n_evidence          = {sm.get('n_evidence')}")
print(f"  fallback_level_max  = {sm.get('fallback_level_max')}")
print(f"  human_review_needed = {sm.get('human_review_needed')}")
if sm.get('human_review_reason'):
    print(f"  human_review_reason = {sm.get('human_review_reason')}")

if expect == "done":
    ok = (status == "done" and not sm.get("human_review_needed") and n_features >= 1)
    if not ok:
        print(f"ASSERT_FAIL: expected status=done + no human review + n_features>=1")
        sys.exit(4)
elif expect == "needs_human":
    ok = status in ("needs_human", "done") and n_features >= 1
    if not ok:
        print(f"ASSERT_FAIL: expected status in (needs_human, done) + n_features>=1")
        sys.exit(4)
# expect == "any" 不做业务断言，只要 workflow 结束就算 pass
elif expect == "any":
    if status is None:
        print("ASSERT_FAIL: no status in output")
        sys.exit(4)
print("ASSERT_OK")
PY
)"
  local assert_rc=$?
  echo "$assert_out" | sed 's/^/    /'

  if [[ $assert_rc -eq 0 ]]; then
    _pass "$label"
    return 0
  else
    _fail "$label" "workflow 结束但业务断言未通过（见 ASSERT_FAIL）"
    return 1
  fi
}

# ============================================================
# Step 1 — Python & conda
# ============================================================
echo "==> ${C_BOLD}Step 1: python 环境${C_RESET}"
if PYVER="$(python --version 2>&1)"; then
  echo "    $PYVER"
  if echo "$PYVER" | grep -qE "3\.(1[1-9]|[2-9][0-9])"; then
    _pass "python 3.11+"
  else
    _warn "python 版本" "expected 3.11+, got: $PYVER"
  fi
else
  _fail "python 不可用" "python not found; conda activate med-mas ?"
fi
echo "    CONDA_DEFAULT_ENV=${CONDA_DEFAULT_ENV:-<unset>}"
if [[ "${CONDA_DEFAULT_ENV:-}" == "med-mas" ]]; then
  _pass "conda env 是 med-mas"
else
  _warn "conda env 非 med-mas" "当前=${CONDA_DEFAULT_ENV:-<unset>}"
fi

# ============================================================
# Step 2 — 依赖
# ============================================================
_step "Step 2: 关键依赖可导入" \
      "python -c 'import backend.main,langgraph,openai,httpx,pydantic_settings,lxml,pydicom,wfdb,respx,av,PIL'" \
      python - <<'PY'
import importlib, sys
mods = [
    "backend.main", "langgraph", "openai", "httpx",
    "pydantic_settings", "lxml", "pydicom", "wfdb", "respx",
    "sse_starlette", "fastapi", "uvicorn",
    "av",       # PyAV: 超声多帧 → MP4 编码
    "PIL",      # Pillow: DICOM/ECG PNG 渲染
]
missing = []
for m in mods:
    try:
        mod = importlib.import_module(m)
        # 对 av 顺便打个版本号，方便排查
        if m == "av":
            v = getattr(mod, "__version__", "unknown")
            print(f"  av version = {v}")
    except Exception as e:
        missing.append(f"{m}: {e.__class__.__name__}: {e}")
if missing:
    for l in missing: print("MISSING:", l)
    sys.exit(1)
print(f"OK: {len(mods)} modules")
PY

# ============================================================
# Step 3 — 团队常量清单生效
# ============================================================
_step "Step 3: 团队常量清单生效" \
      "config alias check" \
      python - <<'PY'
import warnings; warnings.filterwarnings("ignore")
from backend.core.config import get_settings
get_settings.cache_clear()
s = get_settings()
print(f"  LLM_API_BASE              = {s.llm.base_url}")
print(f"  LLM_MODEL_NAME            = {s.llm.model_name}")
print(f"  LLM_TEMPERATURE           = {s.llm.temperature}")
print(f"  LLM_TIMEOUT_SECONDS       = {s.llm.timeout_seconds}")
print(f"  RAG_API_BASE              = {s.rag.base_url}")
print(f"  RAG_RETRIEVE_PATH         = {s.rag.retrieve_path}")
print(f"  RAG_REQUEST_STYLE         = {s.rag.request_style}")
print(f"  SYSTEM_MAX_RETRIES        = {s.retry.max_attempts}")
print(f"  MAX_REFLECTION_ITERATIONS = {s.reflection.max_iterations}")
# LLM 必须带 /v1（vLLM OpenAI 兼容路径）
assert s.llm.base_url.endswith("/v1"), f"LLM base_url 缺少 /v1 后缀: {s.llm.base_url}"
# RAG 仅在 ultrarag 契约下要求 /v1；medras/custom 无此约束
rag_style = (s.rag.request_style or "medras").lower()
if rag_style == "ultrarag":
    assert s.rag.base_url.endswith("/v1"), (
        f"RAG request_style=ultrarag 要求 base_url 带 /v1 后缀，实际: {s.rag.base_url}"
    )
else:
    # medras/custom：不强制 /v1，只做提示（避免误配）
    if s.rag.base_url.endswith("/v1"):
        print(f"  [note] request_style={rag_style} 但 base_url 带 /v1；若上游不是 ultrarag 请确认")
assert 1 <= s.retry.max_attempts <= 10
assert 1 <= s.reflection.max_iterations <= 10
PY

# ============================================================
# Step 4 — pytest
# ============================================================
_step "Step 4: pytest 全量" \
      "python -m pytest -q" \
      python -m pytest -q --tb=line

# ============================================================
# Step 5 — 语法/字节码
# ============================================================
_step "Step 5: 全部源文件编译" \
      "python -m compileall -q backend" \
      python -m compileall -q backend

# ============================================================
# Step 6 — Mock 全链路 e2e
# ============================================================
if [[ -d "data/FA001/110000_01_01_0001" ]]; then
  _run_e2e_step "Step 6: Mock 模式端到端一例" \
                "/tmp/med-mas-preflight-mock.json" \
                "done" \
                --llm mock --rag mock
else
  _warn "Step 6 跳过" "data/FA001/110000_01_01_0001 不存在"
fi

# ============================================================
# Step 7 —（可选）LLM 连通
# ============================================================
if [[ $FULL -eq 1 ]]; then
  _step "Step 7: LLM 连通性 (curl /models + /chat/completions)" \
        "./scripts/test_llm.sh" \
        bash scripts/test_llm.sh
fi

# ============================================================
# Step 8 —（可选）RAG 连通
# ============================================================
if [[ $FULL -eq 1 ]]; then
  _step "Step 8: RAG 连通性 (POST /retrieve)" \
        "./scripts/test_rag.sh" \
        bash scripts/test_rag.sh
fi

# ============================================================
# Step 8a —（可选）LLM-only 端到端（本地开发场景）
# 期待：workflow 收敛为 done 或 needs_human，n_features >= 5
# ============================================================
if [[ $LLM_ONLY -eq 1 ]]; then
  _run_e2e_step "Step 8a: Real 122B + Mock RAG 端到端一例" \
                "/tmp/med-mas-preflight-llm-only.json" \
                "needs_human" \
                --llm live --rag mock
fi

# ============================================================
# Step 9 —（可选）Live 端到端一例（真调 vLLM + MedRAS/UltraRAG）
# 期待：workflow 收敛为 done。若 RAG 未通会 FAIL。
# ============================================================
if [[ $LIVE_E2E -eq 1 ]]; then
  _run_e2e_step "Step 9: Live 端到端一例 (真调 vLLM + MedRAS/UltraRAG)" \
                "/tmp/med-mas-preflight-live.json" \
                "done" \
                --llm live --rag live
fi

# ============================================================
# Summary
# ============================================================
echo
echo "===================== SUMMARY ====================="
for r in "${RESULTS[@]}"; do
  echo "  $r"
done
echo "  ${C_GREEN}pass=${N_PASS}${C_RESET}  ${C_YELLOW}warn=${N_WARN}${C_RESET}  ${C_RED}fail=${N_FAIL}${C_RESET}"
echo

if [[ $N_FAIL -gt 0 ]]; then
  echo "${C_RED}${C_BOLD}Preflight FAILED${C_RESET} — 上面 ✗ 项必须修复后再启动服务"
  exit 1
fi

if [[ $N_WARN -gt 0 ]]; then
  echo "${C_YELLOW}Preflight OK with warnings${C_RESET} — 可以继续，但请留意 ! 项"
  exit 0
fi

echo "${C_GREEN}${C_BOLD}Preflight OK${C_RESET} — 可以 ./scripts/start.sh 启动服务了"
exit 0
