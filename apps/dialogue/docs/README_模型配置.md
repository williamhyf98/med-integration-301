# Dialogue 模型 API 配置

Dialogue 的“系统配置 → 模型”支持管理多个 OpenAI 兼容模型端点，并将配置好的模型暴露给聊天输入栏快速切换。

## 前端能力

- 聊天栏模型下拉直接读取后端 `/models`；与模型 API 注册表保持一致。
- 新增、编辑外部模型 API。
- 用户只配置唯一显示名、Model ID、API Base、API Key；内部 ID 由服务端生成且界面不展示。
- 配置 Think 支持、默认 Think，以及 instruct/think 两组推荐采样参数。
- 配置推荐 Max Tokens 和 benchmark 上限。
- 保存前可使用表单当前值测试连接。
- 已有模型可直接测试 `/models` 连通性和 Model ID 是否匹配。
- runtime 模型可删除；内置模型覆盖后可“恢复内置”。

模型 API 配置新增、修改或删除成功后，前端会重新读取 `/models`：

- 新模型立即出现在聊天栏。
- 修改显示名/能力/推荐参数后立即更新。
- 删除模型后立即从聊天栏移除；若删除的是当前模型，自动回退到仍存在的模型。

## API

### 列出模型配置

```http
GET /model-configs
```

返回字段包括：

```text
internal_id / name（兼容内部字段）/ display_name / api_base / model_id
api_key_configured
supports_think / default_think
recommended_params_instruct / recommended_params_think
recommended_max_tokens / recommended_max_tokens_think
benchmark_max_tokens
source: builtin | runtime | runtime_override
```

API Key 永不回显，只返回 `api_key_configured`。

### 新增

```http
POST /model-configs
Content-Type: application/json
```

示例：

```json
{
  "display_name": "医学模型",
  "api_base": "http://127.0.0.1:8000/v1",
  "model_id": "served-model-id",
  "api_key": "",
  "supports_think": true,
  "default_think": false,
  "recommended_params_instruct": {
    "temperature": 0,
    "top_p": 0.8,
    "top_k": 20,
    "min_p": 0,
    "presence_penalty": 1.5,
    "frequency_penalty": 0,
    "repetition_penalty": 1
  },
  "recommended_params_think": {
    "temperature": 1,
    "top_p": 0.95,
    "top_k": 20,
    "min_p": 0,
    "presence_penalty": 1.5,
    "frequency_penalty": 0,
    "repetition_penalty": 1
  },
  "recommended_max_tokens": 4096,
  "recommended_max_tokens_think": 4096,
  "benchmark_max_tokens": 8192
}
```

### 修改

```http
PUT /model-configs/{internal_id}
```

- `internal_id` 由创建接口返回，仅供前端请求路由使用，不作为用户配置项。
- `display_name` 按 trim + Unicode casefold 全局唯一，不能与内置或其他运行时模型重复。
- `api_key` 缺省或空字符串：保留旧密钥。
- `clear_api_key: true`：删除该模型密钥。

### 删除或恢复

```http
DELETE /model-configs/{internal_id}
```

- `runtime`：删除。
- `runtime_override`：删除覆盖并恢复内置配置。
- 纯 `builtin`：不可删除。

### 测试连接

按已有模型：

```json
{"internal_id": "runtime-model-0123456789ab"}
```

按未保存表单：

```json
{
  "api_base": "http://127.0.0.1:8000/v1",
  "model_id": "served-model-id",
  "api_key": ""
}
```

响应：

```json
{
  "ok": true,
  "latency_ms": 5.2,
  "available_model_ids": ["served-model-id"],
  "matched": true,
  "error": null
}
```

## 持久化与安全

默认注册表：

```text
apps/dialogue/backend/runtime_model_registry.json
```

可通过 `DIALOGUE_MODEL_REGISTRY_FILE` 覆盖。文件：

- 已加入 `.gitignore`
- 原子写入
- 权限设为 `0600`
- 包含 API Key，因此禁止复制到公开交付包

每个模型使用独立 API Key；未设置时回退到全局 `VLLM_API_KEY`。

当前模型管理 API 沿用 Dialogue 现有安全边界，尚无独立管理员认证。正式对外部署前必须为 `/model-configs*`、`/runtime-config` 和 `/system-prompt` 增加管理员鉴权。

## 限制

- 界面只注册 OpenAI 兼容的外部 API，不新增本地 `VLLMModelSpec` 或启动本地模型。
- 模型内部 ID 由服务端自动生成并保持稳定；用户可直接修改显示名，但不能与其他模型重复。
- 注册表损坏时后端忽略运行时配置并继续使用内置模型，不阻断启动。

