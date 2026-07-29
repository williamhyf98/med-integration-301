# med-integration-offline 使用说明

这是 `dialogue + med-trauma + gateway` 的离线自包含交付包。不包含 med-mas；目标机无需运行 `pip install`、`npm install`，也不依赖目标机的 conda 或 Node。

## 目标机前提

- x86_64 Linux，glibc 与构建机兼容。
- 基础系统命令：`bash`、`tar`、`kill`、`nohup`。
- 目标机已安装并启动 vLLM，27B 权重已放在目标机本地。
- 防火墙允许访问网关端口（默认 `3080`）。

应用包不包含 vLLM 和 27B 权重。配套离线包骨架在 `offline/vllm/`，发布目录为 `/local_data/huojianfan/vllm-offline`（conda-pack，不含权重）。

## 首次配置

```bash
cd /path/to/med-integration-offline
cp config/config.env.example config/config.env
```

编辑 `config/config.env`：

```bash
GATEWAY_PORT=3080
LLM_API_BASE=http://127.0.0.1:8030/v1
LLM_MODEL_ID=G9-V-Med
LLM_DISPLAY_NAME=G9-V-Med
```

请求 `<LLM_API_BASE>/models`，返回的 model id 必须与 `LLM_MODEL_ID` 逐字一致。

## vLLM 参考启动命令

模型路径、量化与显存参数必须按实际权重调整：

```bash
python -m vllm.entrypoints.openai.api_server \
  --model /path/to/qwen3.6-27b \
  --served-model-name G9-V-Med \
  --host 0.0.0.0 \
  --port 8030 \
  --dtype auto \
  --max-model-len 16384 \
  --gpu-memory-utilization 0.90
```

单张 4090 通常无法加载 27B FP16/BF16，需要已验证的量化权重或多卡方案。上线前验证文本、单图/多图和流式响应。

## 启停与检查

```bash
bash scripts/start.sh
bash scripts/status.sh
bash scripts/smoke.sh --running
bash scripts/stop.sh
```

首次启动会从目录内归档解出 Python 运行时，不联网。

访问地址：

- `http://<目标机IP>:3080/dialogue/`
- `http://<目标机IP>:3080/med-trauma/`

日志位于 `logs/`，PID 位于 `run/`。

## 可配置参数

| 参数 | 默认 | 说明 |
|------|------|------|
| `GATEWAY_PORT` | `3080` | 浏览器入口 |
| `DIALOGUE_PORT` | `8010` | dialogue 后端 |
| `TRAUMA_PORT` | `8011` | trauma 后端 |
| `LLM_API_BASE` | 构建时地址 | vLLM API，须以 `/v1` 结尾 |
| `LLM_MODEL_ID` | `G9-V-Med` | 须与 `/v1/models` 一致 |
| `LLM_DISPLAY_NAME` | `G9-V-Med` | dialogue 显示名 |
| `TRAUMA_MAX_TOKENS` | `7000` | 最大生成 token |
| `TRAUMA_TIMEOUT` | `600` | 请求超时秒数 |
| `ENABLE_THINKING` | `0` | 是否开启 thinking |

修改配置后先停止再启动。

## 常见问题

### vLLM 不可达或 model id 不匹配

1. 请求 `<LLM_API_BASE>/models`。
2. 检查 vLLM 监听地址、防火墙和端口。
3. 将返回 id 原样填到 `LLM_MODEL_ID`。

若只想先打开页面、暂不连模型，可跳过启动检查：

```bash
SKIP_LLM_CHECK=1 bash scripts/start.sh
```

此时 dialogue / med-trauma 页面可访问，但聊天与推理会失败，直到 `LLM_API_BASE` 指向可用的 vLLM。

### 端口被占用

先停止旧版 med-integration；或修改 `config.env` 中 `3080/8010/8011`。

### Python 运行时初始化失败

确认 `runtime/python-runtime.tar.gz` 完整、磁盘空间足够且系统存在 `tar`。可以删除 `runtime/python/` 后重跑 `scripts/bootstrap-runtime.sh`。

### 页面可打开但 API 返回 502

检查 `logs/dialogue.log`、`logs/trauma.log`。常见原因是后端启动失败、端口冲突或 vLLM 不可达。

### 解压路径与构建机不同

支持。首次启动会重新解出并修复 conda-pack 前缀，不要求使用构建机的绝对路径。

## 数据与备份

持久数据位于：

```text
data/dialogue/chat_history.db
data/dialogue/attachments/
data/dialogue/runtime_logs/
```

备份前先停止服务，再复制整个 `data/`。升级时不要覆盖旧 `data/` 与 `config/config.env`。

## 包内不包含

- med-mas 前端、后端、病例、Node 包和 conda 环境
- RAG / M3D 服务
- torch/vLLM GPU 推理环境
- 27B 模型权重
- 前端 node_modules（仅交付构建后的 dist）

## 在有网机构建机重新组装

```bash
cd /local_data/huojianfan/med-integration-301
bash offline/assemble.sh
```

默认输出 `/local_data/huojianfan/med-integration-offline`。assemble 阶段允许联网安装构建依赖；目标机仅使用组装后的目录。
