# med-mas backend

医疗多智能体系统（med-mas）后端。基于 **Qwen3.5-122B (vLLM) + UltraRAG + LangGraph** 的临床诊断 5-Agent 状态机；实现了输入/知识/输出三级安全围栏、内环自我纠错与外环同行评议。

架构总图请见 [`ARCHITECTURE.md`](ARCHITECTURE.md)。

---

## 快速开始

### 1) 环境准备

```bash
conda activate med-mas
pip install -r requirements.txt
cp .env.example .env       # 按需修改
```

### 2) 一键跑 `data/` 中的样本

按照你能连到什么服务，选一个组合。**LLM 与 RAG 是正交开关**：

| 场景 | LLM | RAG | 命令 |
|---|---|---|---|
| 无外网、纯本地演示 | mock | mock | `python scripts/run_from_data.py` |
| **本地开发**：公网 vLLM 可达、RAG 只有服务器可达 | **live** | mock | `python scripts/run_from_data.py --llm live --rag mock` |
| 服务器：完整真实链路 | live | live | `python scripts/run_from_data.py --mode live` |

`--mode` 是快捷别名（`mock`/`live` 同时应用到 LLM 与 RAG）；若同时给了 `--llm` / `--rag`，后者优先。

预期输出：

- 3 个 parser 自动派发（11 XML + 3 DICOM series + 2 aECG）
- 5 个 Agent 顺序执行 + 一次 Critique → RAG 外环回调
- Mock 模式 <1s 收敛；Live 模式 122B 每次调用约 1-3s，全流程 15-30s
- SOAP 报告落到 `--out` 指定的 JSON 文件（含所有 features / evidence / critique_feedback / errors）

### 3) 服务器 Live 模式（真调 vLLM + UltraRAG）

**一键巡检**（推荐每次拉新代码后先跑）：

```bash
./scripts/preflight.sh                # 只做本地能自证的 6 步（pytest + mock e2e 等）
./scripts/preflight.sh --full         # 附加 LLM + RAG 真实连通性
./scripts/preflight.sh --llm-only     # 附加 --llm live --rag mock 端到端（RAG 未通时验证 workflow 完整收敛）
./scripts/preflight.sh --live-e2e     # 附加 --llm live --rag live 端到端（若 RAG 未通会 FAIL）
```

**关键契约**：
- 每个 e2e 步骤会**真实解析产出 JSON** 并断言 `workflow.status`；不再"进程 exit 0 = 假 OK"
- `test_rag.sh` 会拒绝 4xx / 5xx / 非 JSON / 缺检索数组的响应
- 若 pull 下来后 `Permission denied`，代码里已经通过 `git update-index --chmod=+x` 打上可执行位；若仍然遇到，`chmod +x scripts/*.sh` 一次即可

**启动服务**：

```bash
# 启动服务
./scripts/start.sh --daemon --workers 2

# 触发一次真实诊断（stream 版本走 SSE）
curl -N -X POST http://localhost:8081/v1/diagnose/stream \
    -H "Content-Type: application/json" \
    -d @examples/diagnose_request.json

# 停止
./scripts/stop.sh
```

或者用 CLI 一次跑完 data：

```bash
python scripts/run_from_data.py --mode live --data-dir data/FA001/110000_01_01_0001
```

---

## 核心常量（团队清单）

以下常量在 [`backend/core/config.py`](backend/core/config.py) 中统一维护，业务代码禁止硬编码：

| 常量 | 默认值 | 备注 |
|---|---|---|
| `LLM_API_BASE` | `http://10.31.112.47:8000/v1` | vLLM 端点，必须带 `/v1` |
| `LLM_MODEL_NAME` | `Qwen3.5-122B-A10B-stage3-16k-ckpt212` | 比赛侧；301 侧切换为 `G9-V-Med-9B` |
| `LLM_API_KEY` | `EMPTY` | vLLM 默认留空 |
| `LLM_TEMPERATURE` | `0.1` | 医疗场景锁死极低值 |
| `RAG_API_BASE` | `http://127.0.0.1:18080` | MedRAS 端点（团队真实契约） |
| `SYSTEM_MAX_RETRIES` | `3` | 网络波动 / 5xx 最大重试次数（1s→3s→7s+jitter） |
| `MAX_REFLECTION_ITERATIONS` | `2` | 内环 & 外环反思循环上限（Scribe/Critique 共享） |

细分覆盖（可选）：

```
REFLECTION_MAX_SCRIBE_REFLECTIONS_OVERRIDE=3
REFLECTION_MAX_CRITIQUE_CALLBACKS_OVERRIDE=5
```

## RAG 对接契约

med-mas 的 RAG 客户端同时支持三种真实契约，通过 `RAG_REQUEST_STYLE` 切换：

### 1) MedRAS 团队真实契约（当前默认，`RAG_REQUEST_STYLE=medras`）

```
POST <RAG_API_BASE><RAG_RETRIEVE_PATH>          # 默认 /retrieve
{
  "query": "查询字符串",
  "top_k": 6,
  "max_chars_per_chunk": 300                    # 服务端按此裁剪每个 chunk
}

# 响应期望
{
  "question": "...",
  "top_k": 6,
  "results": [
    {
      "rank": 1,
      "score": 0.91,
      "chunk_id": "chunk_alpha_001",             # → evidence_id (会加 mr_ 前缀)
      "doc_id": "guideline_hf_2024",
      "title": "《...指南》",                     # → source_title
      "section_title": "第三章 药物治疗",
      "data_layer": "A1",                        # → grade
      "evidence_grade": "A",
      "evidence_quality": "high",
      "evidence_ids": ["ev_hf_1", "ev_hf_2"],
      "retrieval_blocked_by_assets": false,      # → retrieval_blocked
      "text": "..."                               # → snippet
    }
  ],
  "context": "..."
}
```

字段映射（med-mas 侧）：
- `chunk_id` → `evidence_id`（前缀 `mr_` 与 UltraRAG 的 `ur_`、影像 finding 的 `img_/ecg_` 区分）
- `text` → `snippet`；`title` → `source_title`；`data_layer` → `grade`
- `retrieval_blocked_by_assets` → `retrieval_blocked`（真则触发 §2.1 L2 围栏警告）
- `evidence_ids / doc_id / section_title / rank / evidence_grade / evidence_quality` 挂进 `EvidenceItem.metadata`

### 2) UltraRAG 官方契约（`RAG_REQUEST_STYLE=ultrarag`）

按 [UltraRAG 官方 `retriever_deploy_search`](https://github.com/OpenBMB/UltraRAG/blob/main/servers/retriever/src/retriever.py) 契约：

```
POST <RAG_API_BASE><RAG_RETRIEVE_PATH>          # 通常 /search
{
  "query_list": ["查询字符串"],                   # 数组
  "top_k": 6,
  "query_instruction": ""                        # 可选前缀
}

# 响应期望
{
  "ret_psg": [                                    # 二维字符串数组或字典数组
    ["passage 1", "passage 2", ...]
  ]
}
```

med-mas 侧对 UltraRAG 响应的补齐规则：
- 因 UltraRAG 原生响应**没有 `evidence_id`**，med-mas 用 SHA1 生成 `ur_<12hex>` 稳定 ID
- 因 UltraRAG 原生响应**没有 `retrieval_blocked`**，默认 False

### 3) 自定义结构化契约（`RAG_REQUEST_STYLE=custom`）

若 RAG 侧已经返回结构化 dict（每条 evidence 自带 `evidence_id / retrieval_blocked / grade`），把 `RAG_REQUEST_STYLE=custom` 与 `RAG_RESPONSE_STYLE=custom` 打开即可切回自定义模式，字段名可通过 `RAG_EVIDENCE_FIELD` / `RAG_BLOCKED_FIELD` 覆写。

### 探测部署位置

**不确定 RAG 部署在哪个端口？** 用探测脚本（同时尝试 MedRAS 与 UltraRAG 契约）：

```bash
./scripts/probe_rag.sh                          # 扫默认几个端口 + /retrieve /search 路径
./scripts/probe_rag.sh 127.0.0.1:18080 127.0.0.1:8080   # 手动指定候选
```
命中 `[200]` 且看到 `MedRAS results hit=N` 或 `UltraRAG ret_psg hit=N` 即为找到正确的 RAG server。

---

## 目录结构

```
backend/
├── main.py                          FastAPI 入口 + lifespan
├── api/{schemas,routes}.py          /diagnose (sync/stream/get/resume) + /healthz
├── core/
│   ├── config.py                    5 组 pydantic-settings 单例
│   ├── state.py                     PatientState (TypedDict + Annotated reducer)
│   ├── workflow.py                  LangGraph 编排 + 5 条件边路由
│   └── checkpointer.py              Postgres → Redis → Memory 三级回退
├── agents/                          5 个原子 Agent（Orchestrator/Specialist/RAG/Scribe/Critique）
├── prompts/                         全部 prompt 字面量集中管理
├── rules/
│   ├── security_filters.py          L1: PII 脱敏 + Prompt 注入检测
│   └── clinical_contra.py           L3: 可扩展临床禁忌规则引擎
├── parsers/
│   ├── hl7_xml_parser.py            HL7 v3 CDA 文书
│   ├── dicom_parser.py              pydicom → series 元数据
│   └── ecg_parser.py                wfdb + aECG XML 双入口
└── utils/
    ├── logger.py                    结构化 JSON/human 日志 + ContextVar 上下文透传
    ├── llm_client.py                122B 唯一入口，3 段降级 (json→cleaned→regex→markdown)
    └── rag_client.py                UltraRAG 唯一入口
scripts/
├── start.sh / stop.sh               服务器 bash 启动/停止
├── test_llm.sh / test_rag.sh        连通性冒烟
└── run_from_data.py                 从 data 一键跑（mock/live 双模）
tests/                               53 个 pytest 用例
```

---

## 测试

```bash
pytest -ra          # 全部（1.76s）
pytest tests/test_workflow_e2e.py -v   # 只跑端到端
pytest tests/test_clinical_contra.py::test_renal_nsaid_block_when_renal_abnormal -v
```

覆盖：

| 文件 | 覆盖 |
|---|---|
| `test_config.py` | 团队常量清单默认值 + alias（`LLM_API_BASE` / `SYSTEM_MAX_RETRIES` / `MAX_REFLECTION_ITERATIONS`）|
| `test_state.py` | `initial_state` / `escalate_fallback` / TypedDict reducer |
| `test_security.py` | PII 10 种模式 + Prompt 注入 7 类 |
| `test_clinical_contra.py` | L3 规则命中 + trigger 过滤 + 自定义规则集 |
| `test_llm_client.py` | 重试 + 3 段降级 + BadRequest 立即失败 |
| `test_rag_client.py` | respx mock MedRAS + UltraRAG + retrieval_blocked 识别 + 5xx 退避 |
| `test_parsers.py` | 用真实样本验证 3 个 parser |
| `test_workflow_e2e.py` | 端到端收敛 + L1 注入拦截 + PII 脱敏 |

---

## 常见 API

### `POST /v1/diagnose`（同步）

请求体见 [`backend/api/schemas.py::DiagnoseRequest`](backend/api/schemas.py)：

```json
{
  "patient_id": "FA001",
  "raw_bundle": { "patient_id": "FA001", "xml_documents": [...], "dicom_series": [...], "ecg_records": [...] },
  "client_trace_id": null
}
```

### `POST /v1/diagnose/stream`（SSE）

事件类型：
```
workflow.begin | node.done | critique.feedback | report.partial
report.final | human_review | workflow.done | error | heartbeat
```

### `GET /v1/diagnose/{trace_id}`

获取当前会话状态（未收敛时也可查看已产出的 features / evidence / draft）。

### `POST /v1/diagnose/{trace_id}/resume`

主治医生审批：`approve / reject / modify`（后者需附 `override_report`）。

### `GET /healthz`

```json
{ "status": "ok", "version": "0.1.0",
  "checkpointer_backend": "postgres",
  "persistent": true,
  "llm_endpoint": "http://10.31.112.47:8000/v1",
  "rag_endpoint": "http://127.0.0.1:18080",
  "llm_model": "Qwen3.5-122B-A10B-stage3-16k-ckpt212" }
```

---

## 前端集成（组长 React 前端）

前端项目在服务器 `/local_data/medical/models/G9-V-Med-Demo/g9v_med`（React 19 + Vite + Ant Design 6）。本仓库在 `frontend/` 目录放本地副本，前后端联调步骤参见 [`frontend/README.md`](frontend/README.md)。

后端为它提供**7 个 `/api/diagnosis/*` 接口**（对齐前端 `DiagnosisWorkspace.jsx` 已使用的 URL/字段契约）+ SQLite 存储 + 3 个 `/static/*` 挂载：

| 接口 | 用途 |
|---|---|
| `GET /api/diagnosis/cases` | 列出服务器/上传的所有病例（含每例最新报告状态） |
| `GET /api/diagnosis/sample-case?case_id=X` | 加载单例：sources[] + summaries[]（左侧展示） |
| `POST /api/diagnosis/parse-sources` | 前端上传病例（multipart files + rel_paths） → 落 `data/uploads/upload_<uuid>/` |
| `GET /api/diagnosis/source-view?case_id&rel` | 查看单份源文件（XML 全文 / DICOM 列表） |
| `GET /api/diagnosis/dicom-frame?case_id&rel&frame&max_side` | DICOM 单帧渲染成 PNG |
| `POST /api/diagnosis/generate-plan` (form: case_id, chief_complaint) | 触发完整 workflow → 返回 9 段 Markdown 报告 |
| `GET /api/diagnosis/report/{case_id}` | 从 SQLite 读某例最新报告（不重跑 workflow） |
| `POST /api/diagnosis/batch` (body: case_ids[]) | 批量并发生成多例报告 |

**静态挂载**：
- `/static/derived/*` → `data/derived/`（DICOM PNG / ECG PNG / US MP4）
- `/static/uploads/*` → `data/uploads/`（前端上传的原始文件）
- `/static/data/*`    → `APP_DATA_ROOT/`（服务器已有病例的原始文件）

**存储层**：SQLite（默认 `data/med-mas.db`，路径由 `APP_DB_PATH` 覆写）；两张表：
- `cases`：病例元数据（case_id / title / source_type=server|upload / data_dir / file_count / 时间戳）
- `reports`：每例最新诊疗报告（report_md / sections_md / citations / warnings / rag_evidence / status / duration_ms）

启动 SQLite 自动 `CREATE TABLE IF NOT EXISTS`（idempotent）+ 开 WAL 模式支持并发写。

---

## 批量并发（40 例场景）

比赛现场跑 40 例走 `scripts/run_batch.py`（默认 `APP_MAX_CONCURRENT_CASES=8`）：

```bash
# 跑 APP_DATA_ROOT 下全部 case
python scripts/run_batch.py --out-dir /tmp/batch_reports --concurrency 8 --mode live

# 只跑指定 case_id
python scripts/run_batch.py --case-ids FA001 FA002 FA003 --mode live

# mock 快速烟测（不消耗算力）
python scripts/run_batch.py --mode mock
```

产出（`--out-dir` 内）：
- `<case_id>.md` — 9 段 Markdown 报告
- `<case_id>.json` — 完整 GeneratePlanResponse（含 sections_md / citations / rag_evidence / imaging/ecg references）
- `_summary.json` — 40 例汇总（status / duration_ms / error）

40 例 × 单例 60-120s（含 vLLM 推理）÷ 并发 8 ≈ **5-15 分钟**（依 vLLM 侧承载能力）。

---

## 日志约定

所有日志走 [`backend.utils.logger`](backend/utils/logger.py)：

- 生产：`APP_LOG_FORMAT=json` — 一行一 JSON，字段含 `ts / level / logger / msg / module / func / line / ctx.{request_id,patient_id,trace_id,node,agent,attempt,llm_request_id,rag_request_id,fallback_level,...}`
- 本地：`APP_LOG_FORMAT=human` — 彩色可读
- 上下文透传通过 `ContextVar`，跨 async 边界不丢：一次 SSE 请求日志会自动串成 `request_id → node → agent → llm_request_id` 的链路

关键日志事件（可直接 grep）：

| 事件 | 描述 |
|---|---|
| `workflow.route ... -> ...` | 条件边路由决策 |
| `security.scrub done` | L1 输入围栏结果 |
| `clinical_contra.check done` | L3 规则命中统计 |
| `llm.chat_json degraded to ...` | LLM 结构化降级级别 |
| `rag.retrieve ok` | RAG 命中 / blocked 数 |
| `scribe.iter audit` | Scribe 内环审查结论 |
| `critique.done` | Critique 反馈 / reroute 决策 |

---

## 铁律速览

1. **所有大模型调用**必须走 `backend.utils.llm_client.LLMClient`，其他任何地方禁止 `import openai`。
2. **所有 RAG 调用**必须走 `backend.utils.rag_client.RAGClient`。
3. **所有 prompt 字面量**必须放在 `backend/prompts/`；Agent 只能 import build 函数。
4. **所有 IP / 模型名 / 迭代上限**必须从 `backend.core.config.get_settings()` 读取；禁止硬编码。
5. **所有 evidence 引用**必须携带 `evidence_id`，Scribe 内环 + Critique 都会做白名单校验。
6. **命中 `retrieval_blocked=True`** 时 report.warnings 必须原文包含警告文案（架构 §2.1）。
