---
name: war-trauma-rag-demo
description: >-
  G9-V-Med-Demo 中战创伤 RAG 实验入口的开发与运维指南。涵盖 5177 前端入口、
  RAG 开关、检索模块、embedding 服务依赖、环境变量和调试排查。
  当用户提及 5177、战创伤 RAG、enable_rag、war_trauma_rag、RAG 检索来源、
  检索增强或该 Demo 的 RAG 相关问题时使用。
---

# 战创伤 RAG 实验入口指南

## 架构概览

```text
用户浏览器 (:5177 RAG 实验前端)
       │
       │ FormData: enable_rag=true, rag_top_k=3
       ▼
FastAPI serve_vllm.py (:8000)
       │
       ├── war_trauma_rag.py ──→ Embedding 服务 (:65507)
       │     │                    Qwen3-VL-Embedding-2B
       │     │                    GPU 4
       │     ▼
       │   FAISS/numpy 检索
       │   corpus: war_trauma_books_chunks.jsonl (16421 chunks)
       │   embedding: war_trauma_books_embedding.npy
       │     │
       │     ▼ top-k sources
       │   注入本轮 user prompt（不改写历史）
       │
       ▼
当前选择的 vLLM 模型 (:8100 或 :8102)
       │
       ▼
流式回答 + rag_sources 元信息
```

隔离策略：
- `5173`：原版九格 Demo，`npm run dev`，不显示 RAG 开关
- `5177`：RAG 实验入口，`npm run dev:rag`，由 `VITE_ENABLE_RAG_DEMO=true` 启用

## 前置条件

| 组件 | 说明 |
|------|------|
| Embedding 服务 | `Qwen/Qwen3-VL-Embedding-2B` 运行在 `127.0.0.1:65507`，GPU 4 |
| 语料库 | `/local_data/medical/Med-Rag/UltraRAG/output/corpus/war_trauma_books_chunks.jsonl` |
| 向量矩阵 | `/local_data/medical/Med-Rag/UltraRAG/embedding/war_trauma_books_embedding.npy` |
| G9 Demo 后端 | `serve_vllm.py` 运行在 `:8000` |
| vLLM 模型 | 至少一个生成模型在 `:8100` 或 `:8102` |

启动 embedding 服务（如果未运行）：

```bash
conda activate med-rag
cd /local_data/medical/Med-Rag/UltraRAG
bash script/vllm_serve_emb.sh
# 验证：curl http://127.0.0.1:65507/v1/models
```

## 快速启动

### 1. 启动后端（如果未运行）

```bash
cd /local_data/huojianfan/med-integration-301
/root/miniconda3/envs/Med_display/bin/python3 serve_vllm.py
```

### 2. 启动 5177 RAG 实验前端

```bash
cd /local_data/huojianfan/med-integration-301/g9v_med
npm run dev:rag
# 访问 http://<host>:5177/
```

### 3. 使用

1. 在 5177 页面左侧看到「使用战创伤 RAG」开关
2. 勾选后可调整 Top K（1-8）
3. 发送问题，回答会附带可折叠的「检索来源」卡片

## 关键文件

| 文件 | 角色 |
|------|------|
| `war_trauma_rag.py` | RAG 检索模块：加载 corpus/embedding，调用 embedding 服务，numpy top-k |
| `serve_vllm.py` | 后端：`/chat` 的 `enable_rag` 字段、`/rag/status`、`/rag/retrieve` |
| `g9v_med/src/App.jsx` | 前端：RAG 开关、SSE `rag_sources` 解析、检索来源展示 |
| `g9v_med/package.json` | `npm run dev:rag` 脚本 |

## 环境变量

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `WAR_TRAUMA_RAG_DIR` | `/local_data/medical/Med-Rag/UltraRAG` | corpus 和 embedding 根目录 |
| `WAR_TRAUMA_EMB_BASE` | `http://127.0.0.1:65507/v1` | Qwen3-VL embedding 服务地址 |
| `WAR_TRAUMA_EMB_MODEL` | `qwen3-vl-embedding` | embedding 模型名 |
| `WAR_TRAUMA_TOP_K` | `3` | 默认检索条数 |
| `WAR_TRAUMA_MAX_TOP_K` | `8` | 最大允许检索条数 |
| `VITE_ENABLE_RAG_DEMO` | 未设置 | 前端是否启用 RAG UI，`npm run dev:rag` 自动设为 `true` |

## API 接口

### POST /chat（RAG 扩展字段）

| 字段 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `enable_rag` | bool | `false` | 是否启用 RAG |
| `rag_top_k` | int | `3` | 检索条数 |
| `rag_corpus` | str | `war_trauma` | 语料库名称 |

RAG 开启时，流式响应在 token 前先发送 `{"rag_sources": [...]}` 元信息。

### GET /rag/status

返回 corpus 文件、embedding 文件和 embedding 服务的可用状态。

### POST /rag/retrieve

只做检索不生成。入参：`prompt`、`image[]`、`rag_top_k`、`rag_corpus`。

## 工作原理

1. 前端传 `enable_rag=true` 到 `/chat`
2. 后端调用 `war_trauma_rag.py` 的 `WarTraumaRAG.retrieve()`
3. 检索模块把用户问题（和图片）发给 embedding 服务，得到 query 向量
4. numpy 余弦相似度搜索已加载的 embedding 矩阵，取 top-k
5. 用 `build_augmented_prompt()` 把教材证据注入本轮 user text
6. 注入后的 prompt 仅用于这次模型请求，不写入 `session_context` 和 DB 用户消息
7. DB 中 assistant 消息记录 `enable_rag=1` 和 `rag_sources_json`

## 排查问题

### RAG 开关不显示

确认用 `npm run dev:rag` 启动前端（端口 5177）。普通 `npm run dev` 不会设置 `VITE_ENABLE_RAG_DEMO`。

### /rag/status 返回 available=false

检查：
1. corpus 文件是否存在：`ls /local_data/medical/Med-Rag/UltraRAG/output/corpus/war_trauma_books_chunks.jsonl`
2. embedding 文件是否存在：`ls /local_data/medical/Med-Rag/UltraRAG/embedding/war_trauma_books_embedding.npy`
3. 如果缺失，需要先运行语料构建和索引构建，参见 Med-Rag 项目的 `war-trauma-xlsx-rag` skill

### 检索报错 embedding 服务不可用

```bash
curl http://127.0.0.1:65507/v1/models
```

如果无响应，需要在 GPU 4 上启动 embedding 服务：

```bash
conda activate med-rag
cd /local_data/medical/Med-Rag/UltraRAG
bash script/vllm_serve_emb.sh
```

### 5173 原版受到影响

不应该出现。`/chat` 的 `enable_rag` 默认为 `false`，5173 前端不传此字段。如果 5173 出现异常，检查后端 `serve_vllm.py` 是否正确导入了 `war_trauma_rag`（即使导入失败也只影响 RAG 功能，不影响正常问答）。

## Git 分支

RAG 改造在 `feature/war-trauma-rag-demo` 分支上进行。稳定版在 `feature/lingshu-32b` 分支的 `7d60796` 提交。
