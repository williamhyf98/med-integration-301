# API 对接文档（dialogue）

后端入口：`apps/dialogue/backend/serve_vllm.py`  
Swagger：启动后访问 `http://<host>:8000/docs`

## 常用接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/models` | 模型列表与 `default_model` |
| GET | `/vllm/status` | 本机托管 vLLM 状态（远程默认时可能 `vllm_ready=false`，属正常） |
| POST | `/chat` | 多模态对话（multipart，支持 stream） |
| GET | `/sessions` | 会话列表 |
| GET | `/history/{session_id}` | 会话历史 |
| POST | `/war-trauma/analyze` | 战创伤分析 SSE |
| GET | `/task-modes` | 任务模式 |
| GET/POST | `/rag/*` | RAG 检索相关 |
| POST | `/diagnosis/generate-plan` | 多源诊疗方案 |

## 前端代理

开发态 Vite（`apps/dialogue/frontend/vite.config.js`）将 `/api/*` 代理到 `http://127.0.0.1:8000`。

## 远程推理

默认对话请求会转发到 `VLLM_122B_API_BASE`（OpenAI 兼容 `/v1/chat/completions`）。
