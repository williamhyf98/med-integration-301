---
name: g9v-med-demo-ops
description: Operate the G9-V-Med-Demo frontend/backend, check tmux/process/GPU state, recover the 5173 demo, and add vLLM-backed models. Use when the user asks about starting the medical demo, missing history/model list, frontend port 5173, backend port 8000, GPU 4/5 vLLM, tmux demo sessions, or adding new model paths.
---

# G9-V-Med Demo Ops

## Scope

Use this skill for `/local_data/huojianfan/med-integration-301`.

Main components:
- Frontend: `g9v_med`, Vite React, port `5173`.
- Backend: `serve_vllm.py`, FastAPI, port `8000`.
- Managed vLLM: default port `8100`; backend starts/stops the vLLM child process.
- Default GPU pair for this demo: `VLLM_GPUS=4,5`.
- Python env: `/root/miniconda3/envs/Med_display/bin/python3`.
- Chat history DB: `chat_history.db`.

## Current Demo-Specific Changes

The demo has been adjusted so remote/forwarded access through `http://localhost:5173` works:
- `g9v_med/src/App.jsx`: default `API_BASE` is `/api`, not `localhost:8000` or a fixed server IP.
- `g9v_med/vite.config.js`: Vite proxies `/api` to `http://127.0.0.1:8000`.
- `g9v_med/src/App.jsx`: removed the old two-model frontend filter; all models returned by `/models` are visible.
- `g9v_med/src/App.jsx`: fallback model list includes `0516-13000`.
- `serve_vllm.py`: added model `0516-13000` at `/local_data/work/models/0516-13000`.

If the page still shows `http://localhost:8000` in warnings, the browser is using old JS; ask the user to hard refresh `Ctrl+Shift+R`.

## Check Current State

Run these checks before restarting anything:

```bash
tmux ls
ss -tlnp | awk '/:5173|:8000|:8100/ {print}'
curl -s http://127.0.0.1:5173/api/models | python3 -m json.tool
curl -s http://127.0.0.1:5173/api/sessions | python3 -c "import json,sys; d=json.load(sys.stdin); print(len(d)); print(d[0]['title'] if d else 'empty')"
curl -s http://127.0.0.1:5173/api/vllm/status | python3 -m json.tool
nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader
```

Expected healthy state:
- `5173`, `8000`, and `8100` are listening.
- `/api/models` returns all backend models, including `0516-13000`.
- `/api/sessions` returns existing history.
- `/api/vllm/status` has `"vllm_ready": true` and empty `"error"`.

## Existing tmux

Relevant existing tmux sessions:
- `med-display-backend`: used by `deploy_demo.sh`; preferred managed deployment session.
- `med-demo`: older comparison script session.

Prefer `deploy_demo.sh` for a clean restart because it creates/uses `med-display-backend` with `backend` and `frontend` windows and lets `serve_vllm.py` manage vLLM.

## Restart Frontend and Backend

Recommended clean restart:

```bash
cd /local_data/huojianfan/med-integration-301
VLLM_GPUS=4,5 DEMO_DEFAULT_MODEL=G9-V-Med-0417-49000 bash deploy_demo.sh
```

Then inspect:

```bash
tmux attach -t med-display-backend
```

Manual backend restart if needed:

```bash
cd /local_data/huojianfan/med-integration-301
VLLM_GPUS=4,5 DEMO_DEFAULT_MODEL=G9-V-Med-0417-49000 \
  /root/miniconda3/envs/Med_display/bin/python3 serve_vllm.py
```

Manual frontend restart if needed:

```bash
cd /local_data/huojianfan/med-integration-301/g9v_med
npm run dev -- --host 0.0.0.0 --port 5173
```

Do not set `VITE_API_BASE` unless the user explicitly wants a fixed external backend URL; the default `/api` proxy is preferred.

## Recover Common Failures

Missing history or "模型列表加载失败":
1. Check `curl http://127.0.0.1:5173/api/models`; if it fails, frontend proxy or backend is down.
2. Check `curl http://127.0.0.1:8000/models`; if it fails, backend is down or still in startup.
3. Check `/tmp/serve_vllm.log` and latest `runtime_logs/vllm/*.log`.
4. If browser warning mentions `localhost:8000`, ask for hard refresh.

GPU 4/5 still occupied after killing backend:
1. Inspect compute processes:
   ```bash
   nvidia-smi --query-compute-apps=pid,gpu_bus_id,used_memory --format=csv,noheader
   ps -p <pid1>,<pid2> -o pid,user,cmd --no-headers
   ```
2. Only kill root-owned stale `VLLM::Worker` processes that belong to this demo. Do not kill other users' jobs without explicit user approval.

## Add a New vLLM Model

Edit `serve_vllm.py` in two places.

1. Add a `VLLM_MODEL_SPECS` entry:

```python
"model-display-name": VLLMModelSpec(
    path="/absolute/path/to/model",
),
```

For Qwen3.5-9B based 2-GPU models, keep defaults unless there is a reason to change:
- `tensor_parallel_size=2`
- `max_model_len=32768`
- `gpu_memory_utilization=0.40`
- `reasoning_parser="qwen3"`

2. Add a `MODELS` entry:

```python
"model-display-name": ModelEndpoint(
    name="model-display-name",
    api_base=VLLM_API_BASE,
    model_id="/absolute/path/to/model",
    recommended_max_tokens=4096,
    recommended_max_tokens_think=4096,
),
```

Example already present:

```python
"0516-13000": VLLMModelSpec(
    path="/local_data/work/models/0516-13000",
)

"0516-13000": ModelEndpoint(
    name="0516-13000",
    api_base=VLLM_API_BASE,
    model_id="/local_data/work/models/0516-13000",
    recommended_max_tokens=4096,
    recommended_max_tokens_think=4096,
)
```

After editing:

```bash
python -m py_compile /local_data/huojianfan/med-integration-301/serve_vllm.py
cd /local_data/huojianfan/med-integration-301
VLLM_GPUS=4,5 DEMO_DEFAULT_MODEL=<model-display-name> bash deploy_demo.sh
curl -s http://127.0.0.1:5173/api/models | python3 -m json.tool
```

If the new model should merely appear in the selector but not be preloaded, keep `DEMO_DEFAULT_MODEL` as the previous stable model and let the user switch in the UI.

