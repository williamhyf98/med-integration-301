---
name: war-trauma-rag-demo
description: >-
  med-integration-301 dialogue 中战创伤 RAG 实验入口。涵盖 5177 前端、
  enable_rag、war_trauma_rag、embedding 服务与排查。当用户提及 5177、
  战创伤 RAG、检索增强或 rag_sources 时使用。
---

# 战创伤 RAG 实验入口指南

## 架构概览

```text
用户浏览器 (:5177 RAG 实验前端)
       │  FormData: enable_rag=true, rag_top_k=3
       ▼
FastAPI apps/dialogue/backend/serve_vllm.py (:8000)
       │
       ├── war_trauma_rag.py ──→ Embedding 服务 (:65507)
       │     │                    Qwen3-VL-Embedding-2B
       │     ▼
       │   FAISS/numpy 检索（战创伤教材 chunks）
       │     ▼ top-k → 注入本轮 user prompt
       ▼
当前选择的生成模型（默认远程 122B，或本机 vLLM）
       ▼
流式回答 + rag_sources
```

隔离：
- `5173`：`npm run dev`（稳定版），不显示 RAG 开关
- `5177`：`npm run dev:rag`（`VITE_ENABLE_RAG_DEMO=true`）

## 前置条件

| 组件 | 说明 |
|------|------|
| Embedding | `127.0.0.1:65507`，`Qwen/Qwen3-VL-Embedding-2B` |
| 语料 | `/local_data/medical/Med-Rag/UltraRAG/output/corpus/war_trauma_books_chunks.jsonl` |
| 向量 | `/local_data/medical/Med-Rag/UltraRAG/embedding/war_trauma_books_embedding.npy` |
| dialogue 后端 | `:8000` |

```bash
conda activate med-rag
cd /local_data/medical/Med-Rag/UltraRAG
bash script/vllm_serve_emb.sh
# curl http://127.0.0.1:65507/v1/models
```

## 快速启动

```bash
# 后端（若未运行）
cd /local_data/huojianfan/med-integration-301
bash start.sh

# RAG 前端
cd /local_data/huojianfan/med-integration-301/apps/dialogue/frontend
npm run dev:rag
# http://<host>:5177/
```

使用：左侧「使用战创伤 RAG」→ 调 Top K → 发送问题，看「检索来源」。

## 关键文件

| 文件 | 角色 |
|------|------|
| `apps/dialogue/backend/war_trauma_rag.py` | 检索模块 |
| `apps/dialogue/backend/serve_vllm.py` | `/chat` 的 `enable_rag`、`/rag/*` |
| `apps/dialogue/frontend/src/App.jsx` | RAG UI + `rag_sources` |
| `apps/dialogue/frontend/package.json` | `dev:rag` 脚本 |

## 环境变量

| 变量 | 默认 | 说明 |
|------|------|------|
| `WAR_TRAUMA_RAG_DIR` | `/local_data/medical/Med-Rag/UltraRAG` | corpus/embedding 根 |
| `WAR_TRAUMA_EMB_BASE` | `http://127.0.0.1:65507/v1` | embedding API |
| `WAR_TRAUMA_EMB_MODEL` | `qwen3-vl-embedding` | 模型名 |
| `WAR_TRAUMA_TOP_K` | `3` | 默认条数 |
| `VITE_ENABLE_RAG_DEMO` | `dev:rag` 时为 true | 是否显示 RAG UI |

## API

- `POST /chat`：`enable_rag` / `rag_top_k` / `rag_corpus`
- `GET /rag/status`、`POST /rag/retrieve`

流式时 token 前可能先发 `{"rag_sources":[...]}`。

## 排查

- 开关不显示 → 确认 `npm run dev:rag`（5177）
- `available=false` → 查 corpus/npy 与 embedding 服务
- embedding 挂 → `curl :65507/v1/models`，必要时重跑 `vllm_serve_emb.sh`
- 5173 不应受影响（`enable_rag` 默认 false）
