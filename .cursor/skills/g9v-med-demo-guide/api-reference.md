# API 接口参考

后端基于 FastAPI，默认监听 `0.0.0.0:8000`，完整文档：`http://localhost:8000/docs`。

---

## 对话

### POST /chat

发送消息，支持多图上传、流式/非流式响应。

**Form 参数：**

| 参数 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `prompt` | str | (必填) | 用户输入文本 |
| `session_id` | str | (必填) | 会话 ID，前端用 uuid 生成 |
| `model` | str | (必填) | 模型名，需在 MODELS 中 |
| `image` | UploadFile[] | [] | 多图上传 |
| `max_tokens` | int | 32768 | 最大生成 token 数 |
| `temperature` | float | 0.7 | |
| `top_p` | float | 0.8 | |
| `top_k` | int | 20 | |
| `min_p` | float | 0.0 | |
| `presence_penalty` | float | 1.5 | |
| `frequency_penalty` | float | 0.0 | |
| `repetition_penalty` | float | 1.0 | |
| `stream` | bool | False | 是否流式响应 |
| `use_system_prompt` | bool | True | 是否注入系统提示词 |
| `enable_think` | bool | False | 是否开启 Think 模式 |
| `enable_rag` | bool | False | 是否启用战创伤教材 RAG 检索增强 |
| `rag_top_k` | int | 3 | RAG 检索条数，当前限制 1-8 |
| `rag_corpus` | str | `war_trauma` | RAG 语料库，当前只支持战创伤教材 |

**非流式响应：**
```json
{ "response": "模型回复文本", "processed_image": null }
```

**流式响应（SSE）：**
```
data: {"token": "<think>\n"}
data: {"token": "reasoning content..."}
data: {"token": "\n</think>\n"}
data: {"token": "final answer..."}
data: [DONE]
```

启用 RAG 时，流式 token 前会先返回检索来源：

```
data: {"rag_sources": [{"score": 0.72, "volume": "第1卷", "chapter_path": "...", "preview": "..."}]}
```

错误时：`data: {"error": "message"}`

---

## RAG

### GET /rag/status

检查战创伤 RAG 语料、向量文件和 embedding 服务状态。

### POST /rag/retrieve

只执行检索，不调用生成模型。用于调试 RAG 命中效果。

**Form 参数：**

| 参数 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `prompt` | str | (必填) | 用户问题 |
| `image` | UploadFile[] | [] | 可选图片，多图字段同 `/chat` |
| `rag_top_k` | int | 3 | 检索条数 |
| `rag_corpus` | str | `war_trauma` | 当前只支持战创伤教材 |

### POST /chat/stop/{session_id}

取消正在进行的流式生成。

### POST /chat/stop-think/{session_id}

中断 Think 过程，关闭 `</think>` 标签并跳过后续推理，直接进入回答阶段。

---

## 会话管理

### GET /sessions

返回所有会话列表。

```json
{
  "sessions": [
    { "id": "uuid", "title": "会话标题", "created_at": "2026-04-14 09:00:00" }
  ]
}
```

### GET /history/{session_id}

获取会话消息历史。

**Query 参数：**
- `limit`：消息条数，1-500，默认 100
- `thumb`：bool，默认 true。true 时图片 Base64 截断为缩略信息

```json
{
  "session_id": "uuid",
  "messages": [
    {
      "id": 1,
      "role": "user",
      "content": "文本",
      "images_json": "[base64...]",
      "model": "qwen3.5-9B-0410",
      "use_system_prompt": 1,
      "enable_think": 0,
      "created_at": "..."
    }
  ]
}
```

### DELETE /session/{session_id}

删除会话及其所有消息。

### PUT /session/{session_id}/rename

**Form 参数：** `new_title` (str)

---

## 模型管理

### GET /models

返回可用模型列表与推荐参数。

```json
{
  "models": [
    {
      "name": "qwen3.5-9B-0410",
      "display_name": "qwen3.5-9B-0410",
      "supports_think": true,
      "default_think": true,
      "instruct_preset": { "temperature": 0.7, ... },
      "think_preset": { "temperature": 0.6, ... },
      "recommended_max_tokens": 16384,
      "recommended_max_tokens_think": 16384
    }
  ],
  "default_model": "qwen3.5-9B-0410",
  "backend": "vllm"
}
```

### POST /models/load

切换/预热模型。后端会 stop 旧 vLLM → start 新 vLLM。

**Form 参数：** `model` (str)

### POST /models/unload

卸载当前托管模型，释放 GPU。

**Form 参数：** `model` (str, 可选)

---

## 系统提示词

### GET /system-prompt

```json
{ "prompt": "当前系统提示词文本" }
```

### PUT /system-prompt

**Form 参数：** `prompt` (str)

---

## 状态监控

### GET /vllm/status

```json
{
  "managed": true,
  "external_base": "http://127.0.0.1:8100/v1",
  "current_model": "qwen3.5-9B-0410",
  "loading": false,
  "error": "",
  "vllm_ready": true,
  "vllm_log_path": "runtime_logs/vllm/20260414-xxx.log",
  "db_file": "/...path.../chat_history.db",
  "backend": "vllm"
}
```

**关键字段：**
- `managed`：是否由 VLLMManager 管理（vs 外部 adopted）
- `vllm_ready`：vLLM 是否通过健康检查
- `loading`：是否正在加载/切换模型
- `error`：最近一次错误信息
- `vllm_log_path`：当前 vLLM 日志文件路径

---

## CORS

后端默认允许所有来源（`allow_origins=["*"]`），适合开发/内网 Demo。生产环境应限制。

---

## 前端请求约定

- 所有 POST 使用 `FormData`（非 JSON body）
- 流式请求用 `fetch` + `ReadableStream`，非 Axios
- 图片以 `UploadFile` 多值上传，字段名 `image`
- 会话 ID 由前端生成（uuid v4）
