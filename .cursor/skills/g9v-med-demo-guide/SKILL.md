---
name: g9v-med-demo-guide
description: >-
  九格医学多模态 Demo 项目的开发与运维指南。涵盖项目架构、快速启动、
  添加新模型、环境变量配置、部署脚本、数据库、前端联调等常见任务。
  当用户提及 G9-V-Med-Demo、serve_vllm、deploy_demo、模型切换、
  Think 模式、vLLM 管理或该 Demo 的任何开发/运维问题时使用。
---

# 九格医学多模态 Demo (G9-V-Med-Demo) 开发指南

## 架构概览

```text
┌─────────────────────────────────────────────────┐
│  React + Vite (g9v_med/, port 5173)             │
│  VITE_API_BASE → http://{host}:8000             │
└───────────────────┬─────────────────────────────┘
                    │ HTTP / SSE
┌───────────────────▼─────────────────────────────┐
│  FastAPI  serve_vllm.py  (port SERVE_PORT=8000) │
│  ┌────────────────────────────────────────────┐ │
│  │ VLLMManager  (spawn / adopt / stop)        │ │
│  │ → local vLLM   127.0.0.1:VLLM_PORT(8100)  │ │
│  │ → remote 397B  10.31.112.47:8000/v1        │ │
│  └────────────────────────────────────────────┘ │
│  SQLite  chat_history.db  (WAL, busy_timeout)   │
└─────────────────────────────────────────────────┘
```

**核心文件角色：**

| 文件 | 角色 |
|------|------|
| `serve_vllm.py` | **唯一正式后端入口**。FastAPI + vLLM 子进程管理 + SQLite 持久化 |
| `serve.py` | HuggingFace 直连推理备用入口（不作默认启动） |
| `model_config.py` | 仅供 `serve.py` 使用的 HF 模型注册表，`serve_vllm.py` 不依赖此文件 |
| `deploy_demo.sh` | 一键部署脚本，tmux 中启动后端 + 前端 |
| `g9v_med/` | React + Ant Design 前端，单文件 `App.jsx` |

---

## 快速启动

### 后端

```bash
cd /local_data/huojianfan/med-integration-301
pip install -r requirements.txt          # 首次
python serve_vllm.py                     # 默认 8000 端口
```

启动后访问 `http://localhost:8000/docs` 查看 API 文档。

### 前端

```bash
cd g9v_med && npm install && npm run dev -- --host 0.0.0.0 --port 5173
```

前端通过 `VITE_API_BASE` 指向后端；未设置时自动用 `http://{hostname}:8000`。

### 一键部署

```bash
VLLM_GPUS=4,5 DEMO_DEFAULT_MODEL=qwen3.5-9B-0410 ./deploy_demo.sh
```

脚本在 tmux session `med-display-backend` 下创建 `backend` 和 `frontend` 两个窗口。

---

## 环境变量速查

| 变量 | 默认值 | 作用 |
|------|--------|------|
| `SERVE_PORT` | `8000` | FastAPI 监听端口 |
| `VLLM_PORT` | `8100` | 本地托管 vLLM 端口 |
| `VLLM_GPUS` | `6,7` | 托管模型默认使用的 GPU |
| `VLLM_LINGSHU_GPUS` | `0,1` | Lingshu-32B 专用 GPU |
| `VLLM_PYTHON` | `/root/miniconda3/envs/Med_display/bin/python3` | 拉起 vLLM 的解释器 |
| `VLLM_LOG_DIR` | `runtime_logs/vllm` | vLLM 子进程日志目录 |
| `DEMO_DEFAULT_MODEL` | `Qwen3.5-9B` | 启动时自动预热的模型 |
| `SQLITE_BUSY_TIMEOUT_MS` | `5000` | SQLite busy timeout (ms) |
| `VLLM_START_TIMEOUT_SEC` | `300` | 等待 vLLM 就绪的超时秒数 |
| `VLLM_397B_API_BASE` | `http://10.31.112.47:8000/v1` | 远程 397B 端点 |
| `VLLM_397B_MODEL_ID` | `Qwen3.5-397B-A17B-GPTQ-Int4` | 远程 397B 模型 ID |
| `VLLM_API_KEY` | `EMPTY` | OpenAI client api_key |

---

## 添加新模型（关键工作流）

> 详细字段说明和示例见 [model-guide.md](model-guide.md)

### 本地托管模型（vLLM 管理）

在 `serve_vllm.py` 中分两步：

**Step 1 — 注册 vLLM 启动规格**

在 `VLLM_MODEL_SPECS` dict 中添加条目：

```python
"my-new-model": VLLMModelSpec(
    path="/path/to/model/weights",
    tensor_parallel_size=2,       # GPU 并行数
    max_model_len=32768,          # 上下文长度
    gpu_memory_utilization=0.40,  # GPU 显存比例
    reasoning_parser="qwen3",    # think 模式解析器
    gpus=None,                    # None=用 VLLM_GPUS；或 "0,1" 指定
),
```

**Step 2 — 注册前端可见的模型端点**

在 `MODELS` dict 中添加同名条目：

```python
"my-new-model": ModelEndpoint(
    api_base=VLLM_API_BASE,       # 本地托管
    supports_think=True,
    default_think=True,
    instruct_preset=QWEN35_INSTRUCT_PRESET,
    think_preset=QWEN35_THINK_PRESET,
    recommended_max_tokens=16384,
    recommended_max_tokens_think=16384,
),
```

**两个 dict 的 key 必须完全一致**，前端通过 `/models` 接口获取列表。

### 远程外挂模型（不由 VLLMManager 管理）

只需在 `MODELS` 中添加，`api_base` 指向远程 OpenAI 兼容端点：

```python
"remote-model-name": ModelEndpoint(
    api_base="http://remote-host:port/v1",
    model_id="actual-model-id-on-remote",
    supports_think=True,
),
```

无需在 `VLLM_MODEL_SPECS` 中注册。切换到该模型时后端会自动卸载本地托管实例。

### 模型专用 GPU

如果新模型需要固定 GPU（类似 Lingshu-32B），在 `VLLMModelSpec` 中设置 `gpus`：

```python
gpus=os.environ.get("VLLM_MYMODEL_GPUS", "2,3"),
```

同时在 `deploy_demo.sh` 中补充对应环境变量传递。

---

## 数据库

- **引擎**：SQLite，WAL 模式，`busy_timeout` 可配
- **路径**：`{项目根}/chat_history.db`
- **表**：
  - `sessions`：`id` (TEXT PK), `title`, `created_at`
  - `messages`：`id` (INTEGER PK), `session_id`, `role`, `content`, `images_json`, `model`, `use_system_prompt`, `enable_think`, `created_at`
- **连接**：所有函数通过 `_db_connect()` 获取，自动设置 WAL + busy_timeout + synchronous=NORMAL
- **注意**：图片以 Base64 存储在 `images_json` 中；`session_context` 内存上下文重启会丢失

---

## Think 模式工作原理

1. 前端 `enable_think=true` → 后端 `extra_body.chat_template_kwargs = {enable_thinking: True, thinking_language: "en"}`
2. vLLM `--reasoning-parser qwen3` 将模型输出分为 `reasoning_content` + `content`
3. 后端 `stream_gen()` 将 `reasoning_content` 包裹在 `<think>...</think>` 标签中流式输出
4. 流结束时如果 `think_open=True` 会兜底发出 `</think>`
5. 前端 `parseThinkBlock()` 解析标签，拆分为折叠思考块 + 最终回答
6. 如果模型把最终回答也放在了 reasoning 中（无 content），前端用 `findAnswerStartInThink()` 启发式切分

**stop-think 功能**：前端调用 `/chat/stop-think/{session_id}`，后端收到后关闭 `</think>` 并跳过后续 reasoning。

---

## 常见开发任务

### 修改系统提示词

运行时：`PUT /system-prompt` 接口。代码中：修改 `serve_vllm.py` 顶部 `SYSTEM_PROMPT` 常量。

### 调整默认采样参数

`serve_vllm.py` 中的 `QWEN35_INSTRUCT_PRESET` / `QWEN35_THINK_PRESET` dict，包含 `temperature`、`top_p`、`top_k`、`min_p`、`presence_penalty` 等。每个 `ModelEndpoint` 可单独覆盖。

### 前端 API 地址

`g9v_med/src/App.jsx` 顶部 `API_BASE` 常量，读取 `VITE_API_BASE` 环境变量，未设置时用 `http://{hostname}:8000`。

### 部署脚本调试

```bash
# 查看部署报告
cat .deploy_report.txt

# 查看后端 tmux 窗口
tmux attach -t med-display-backend:backend

# 查看最新 vLLM 日志
ls -lt runtime_logs/vllm/ | head -5
tail -50 runtime_logs/vllm/最新.log
```

### 排查 Think 模式无输出

1. 查 DB：`SELECT content FROM messages ORDER BY id DESC LIMIT 1` — 检查是否有 `</think>` 闭合
2. 查前端 `findAnswerStartInThink()` pattern 列表是否覆盖模型输出的切分标记
3. 查 vLLM 日志确认 `--reasoning-parser` 是否正确配置

---

## 已知技术债

- 图片 Base64 存 SQLite，长期会导致 DB 膨胀
- `session_context` 内存上下文不持久化，重启丢失
- 前端 `App.jsx` 单文件 ~1600 行，未拆分组件
- 无 API 认证/限流
- `serve.py` (HF 备用) 与 `serve_vllm.py` 的模型注册表是独立的，需手动同步

---

## 更多参考

- 详细模型注册字段与示例：[model-guide.md](model-guide.md)
- API 接口全量参考：[api-reference.md](api-reference.md)
