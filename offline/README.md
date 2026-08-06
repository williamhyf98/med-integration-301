# med-integration-offline 使用说明

这是 `dialogue + med-trauma + gateway` 的离线自包含交付包。
**含战创伤 RAG 语料与检索代码**；**不包含 med-mas（重症辅助诊疗助手）**。
目标机无需运行 `pip install`、`npm install`，也不依赖目标机的 conda 或 Node。

## 目标机前提

- x86_64 Linux，glibc 与构建机兼容。
- 基础系统命令：`bash`、`tar`、`kill`、`nohup`。
- 目标机已安装并启动：
  - **生成模型** vLLM（默认 `G9-V-Med`）
  - **RAG embedding** 服务（默认 `qwen3-vl-embedding`，OpenAI 兼容 `/v1`）
- 防火墙允许访问网关端口（默认 `3080`）。

应用包不包含 vLLM、生成模型权重、embedding 模型权重。

## 首次配置

```bash
cd /path/to/med-integration-offline
cp config/config.env.example config/config.env
```

编辑 `config/config.env`（端口、模型、embedding 均可改）：

```bash
GATEWAY_PORT=3080
DIALOGUE_PORT=8010
TRAUMA_PORT=8011

LLM_API_BASE=http://127.0.0.1:8030/v1
LLM_MODEL_ID=G9-V-Med
LLM_DISPLAY_NAME=G9-V-Med

WAR_TRAUMA_EMB_BASE=http://127.0.0.1:65507/v1
WAR_TRAUMA_EMB_MODEL=qwen3-vl-embedding
WAR_TRAUMA_MIN_SCORE=0.75
```

- 请求 `<LLM_API_BASE>/models`，返回的 model id 必须与 `LLM_MODEL_ID` 逐字一致。
- RAG 语料默认使用包内 `data/rag/`（由 `start.sh` 注入 `WAR_TRAUMA_RAG_DIR`）。若要换位置，在 `config.env` 设置 `WAR_TRAUMA_RAG_DIR`。

## 启停与检查

```bash
bash scripts/start.sh
bash scripts/status.sh
bash scripts/smoke.sh --running
bash scripts/stop.sh
```

跳过连通性检查（仅便于先开页面）：

```bash
SKIP_LLM_CHECK=1 SKIP_RAG_CHECK=1 bash scripts/start.sh
```

访问地址：

- `http://<目标机IP>:3080/dialogue/`
- `http://<目标机IP>:3080/med-trauma/`

在 dialogue 系统配置中打开 **RAG 模式** 后，对话会检索战创伤教材并回指来源。

日志位于 `logs/`，PID 位于 `run/`。

## 可配置参数

| 参数 | 默认 | 说明 |
|------|------|------|
| `GATEWAY_PORT` | `3080` | 浏览器入口 |
| `DIALOGUE_PORT` | `8010` | dialogue 后端 |
| `TRAUMA_PORT` | `8011` | trauma 后端 |
| `LLM_API_BASE` | 构建时占位 | 生成模型 API，须以 `/v1` 结尾 |
| `LLM_MODEL_ID` | `G9-V-Med` | 须与 `/v1/models` 一致 |
| `LLM_DISPLAY_NAME` | `G9-V-Med` | dialogue 显示名 |
| `WAR_TRAUMA_RAG_DIR` | `<包根>/data/rag` | 语料与向量根目录 |
| `WAR_TRAUMA_EMB_BASE` | `http://127.0.0.1:65507/v1` | embedding API |
| `WAR_TRAUMA_EMB_MODEL` | `qwen3-vl-embedding` | embedding model id |
| `WAR_TRAUMA_TOP_K` | `3` | 默认检索条数 |
| `WAR_TRAUMA_MIN_SCORE` | `0.75` | 仅注入相似度严格大于该值的片段 |
| `TRAUMA_MAX_TOKENS` | `7000` | 最大生成 token |
| `TRAUMA_TIMEOUT` | `600` | 请求超时秒数 |
| `ENABLE_THINKING` | `0` | 是否开启 thinking |

修改配置后先停止再启动。

## 包内目录要点

```text
med-integration-offline/
├── app/dialogue-backend/     # 含 war_trauma_rag.py
├── app/trauma-backend/
├── static/dialogue|med-trauma/
├── data/rag/                 # 战创伤 corpus + embedding 矩阵
├── data/dialogue/            # 运行时聊天库与附件
├── config/config.env
├── gateway/gateway.mjs
├── runtime/                  # 自带 Node + Python（conda-pack）
└── scripts/
```

## 包内不包含

- med-mas 前端、后端与重症入口
- UltraRAG 完整工程（仅打入检索所需 jsonl + npy）
- embedding / 生成模型权重与 GPU 运行时
- 前端 node_modules（仅交付构建后的 dist）

## 在有网机构建机重新组装

```bash
cd /local_data/huojianfan/med-integration-301
FORCE=1 bash offline/assemble.sh
```

默认输出 `/local_data/huojianfan/med-integration-offline`。
也允许 `OUTPUT=.../med-integration-offline-301`（301 同步线交付名）。
可选：`RAG_SOURCE=/path/to/UltraRAG`、`OUTPUT=...`、`NODE_SOURCE=...`、`REUSE_NODE_RUNTIME=...`、`REUSE_PYTHON_RUNTIME=...`。

## 解压路径与构建机不同

支持。首次启动会重新解出并修复 conda-pack 前缀；运行时路径均相对本包根目录，不要求构建机绝对路径。
