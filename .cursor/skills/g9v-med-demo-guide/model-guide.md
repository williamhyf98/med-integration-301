# 模型注册详细指南

## 数据结构

### VLLMModelSpec（vLLM 启动规格）

定义在 `serve_vllm.py`，控制 vLLM 子进程如何启动：

```python
@dataclass
class VLLMModelSpec:
    path: str                           # 模型权重路径（必填）
    tensor_parallel_size: int = 2       # 张量并行 GPU 数
    max_model_len: int = 32768          # 最大上下文长度
    gpu_memory_utilization: float = 0.40 # GPU 显存使用比例
    reasoning_parser: str = "qwen3"     # Think 模式解析器（空字符串=禁用）
    gpus: Optional[str] = None          # 指定 GPU，None 时用 VLLM_GPUS 环境变量
```

实际启动命令（由 `VLLMManager.start()` 构建）：

```bash
CUDA_VISIBLE_DEVICES={gpus} {VLLM_PYTHON} -m vllm.entrypoints.openai.api_server \
  --model {path} \
  --port {VLLM_PORT} \
  --tensor-parallel-size {tensor_parallel_size} \
  --max-model-len {max_model_len} \
  --gpu-memory-utilization {gpu_memory_utilization} \
  --trust-remote-code \
  --reasoning-parser {reasoning_parser}    # 仅 reasoning_parser 非空时
```

### ModelEndpoint（前端可见端点）

定义在 `serve_vllm.py`，控制前端模型列表和请求路由：

```python
@dataclass
class ModelEndpoint:
    api_base: str = ""                   # OpenAI 兼容端点 URL
    model_id: str = ""                   # 远程模型 ID（空=key 即 ID）
    supports_think: bool = True          # 是否支持 Think 模式
    default_think: bool = True           # 前端默认开启 Think
    instruct_preset: dict = QWEN35_INSTRUCT_PRESET
    think_preset: dict = QWEN35_THINK_PRESET
    recommended_max_tokens: int = 16384
    recommended_max_tokens_think: int = 16384
    benchmark_max_tokens: int = 32768
```

### 默认采样 Preset

```python
QWEN35_INSTRUCT_PRESET = {
    "temperature": 0.7, "top_p": 0.8, "top_k": 20,
    "min_p": 0.0, "presence_penalty": 1.5, "frequency_penalty": 0.0,
    "repetition_penalty": 1.0,
}
QWEN35_THINK_PRESET = {
    "temperature": 0.6, "top_p": 0.95, "top_k": 20,
    "min_p": 0.0, "presence_penalty": 0.0, "frequency_penalty": 0.0,
    "repetition_penalty": 1.0,
}
```

---

## 当前已注册模型

### VLLM_MODEL_SPECS（本地托管）

| Key | 路径 | TP | 显存 | 特殊 GPU |
|-----|------|----|------|----------|
| `qwen3.5-9B-0410` | `/local_data/work/MedEvalKit/Med_model/20260413` | 2 | 0.40 | — |
| `Qwen3.5-9B` | `.../Qwen3.5-9B` | 2 | 0.40 | — |
| `Qwen3.5-9B-stage2-20000` | `.../qwen3.5-9b-stage2-20000` | 2 | 0.40 | — |
| `G9-V-Med-0320` | `.../checkpoint-4890` | 2 | 0.40 | — |
| `Lingshu-32B` | `/local_data/medical/models/Lingshu-32B` | 2 | **0.85** | `VLLM_LINGSHU_GPUS` |

### MODELS（前端可见，含远程）

以上 5 个均在 MODELS 中，`api_base` = `http://127.0.0.1:{VLLM_PORT}/v1`。

额外远程模型：

| Key | api_base | model_id |
|-----|----------|----------|
| `Qwen3.5-397B-A17B-GPTQ-Int4` | `VLLM_397B_API_BASE` | `VLLM_397B_MODEL_ID` |

---

## 添加模型示例

### 示例 1：本地 Qwen 系新模型

```python
# ---- VLLM_MODEL_SPECS ----
"Qwen3.5-14B-Med": VLLMModelSpec(
    path="/local_data/medical/models/Qwen3.5-14B-Med",
    tensor_parallel_size=2,
    max_model_len=32768,
    gpu_memory_utilization=0.45,
    reasoning_parser="qwen3",
),

# ---- MODELS ----
"Qwen3.5-14B-Med": ModelEndpoint(
    api_base=VLLM_API_BASE,
    supports_think=True,
    default_think=True,
),
```

### 示例 2：大参数量模型需要 4 卡

```python
# ---- VLLM_MODEL_SPECS ----
"My-70B-Model": VLLMModelSpec(
    path="/data/models/My-70B",
    tensor_parallel_size=4,
    max_model_len=16384,
    gpu_memory_utilization=0.90,
    reasoning_parser="",             # 不支持 think
    gpus=os.environ.get("VLLM_70B_GPUS", "0,1,2,3"),
),

# ---- MODELS ----
"My-70B-Model": ModelEndpoint(
    api_base=VLLM_API_BASE,
    supports_think=False,
    default_think=False,
    recommended_max_tokens=8192,
),
```

如果通过 `deploy_demo.sh` 部署，在脚本中添加：
```bash
VLLM_70B_GPUS="${VLLM_70B_GPUS:-0,1,2,3}"
```
并在 `tmux send-keys` 行补充 `VLLM_70B_GPUS=$VLLM_70B_GPUS`。

### 示例 3：仅远程推理（不本地托管）

```python
# ---- 只需 MODELS，不需要 VLLM_MODEL_SPECS ----
"External-GPT4o": ModelEndpoint(
    api_base="https://api.openai.com/v1",
    model_id="gpt-4o",
    supports_think=False,
    default_think=False,
),
```

同时需要设置 `VLLM_API_KEY` 环境变量为有效密钥（当前逻辑：所有非 `EMPTY` 的 key 会传给 OpenAI client）。

---

## VLLMManager 生命周期

```text
启动 serve_vllm.py
  │
  ├─ @app.on_event("startup") → _startup_default_model()
  │     ├─ adopt_existing()   # 有现成 vLLM？直接接管
  │     └─ start()            # 无？spawn 新进程，等 health check
  │
  ├─ 用户切换模型 → POST /models/load
  │     ├─ 如果新模型在 VLLM_MODEL_SPECS：stop() 旧 → start() 新
  │     └─ 如果新模型仅在 MODELS（远程）：stop() 本地 → 直连远程
  │
  └─ 退出
        ├─ @app.on_event("shutdown") → vllm_manager.stop()
        └─ atexit → _shutdown_runtime() → vllm_manager.stop()
```

**`start()` 详细流程：**
1. 检查是否同模型已 ready → 直接返回
2. `stop()` 当前进程
3. 构建 `CUDA_VISIBLE_DEVICES`、清理 proxy 环境变量
4. `subprocess.Popen` 启动 vLLM，stdout/stderr → 日志文件
5. 轮询 `GET {VLLM_API_BASE}/models` 直到返回 200 或超时
6. 超时则 `stop()` 并返回 False

**`stop()` 详细流程：**
1. adopted（接管的外部进程）：`lsof -t -i :{VLLM_PORT}` 获取 PID → SIGTERM
2. 自己 spawn 的：SIGTERM → 等 15s → SIGKILL
3. 关闭日志文件句柄
4. sleep 2s 确保端口释放

---

## 非 Qwen 模型的 Think 模式适配

如果新模型不使用 `<think>` 格式（非 Qwen3 系列）：

1. `reasoning_parser` 设为 `""` 或对应解析器名（vLLM 支持 `deepseek` 等）
2. 如果模型完全不支持 think，设 `supports_think=False`
3. 前端会根据 `/models` 返回的 `supports_think` 自动隐藏 Think 开关

如果模型用不同的分隔标记（如 `<reasoning>...</reasoning>`），需要：
- 确认 vLLM 的 reasoning parser 是否支持
- 或在 `stream_gen()` 中调整 `_decode_reasoning()` 的字段名匹配逻辑
