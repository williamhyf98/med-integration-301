# G9-V-Med Demo — 医学多模态模型对比展示平台

本项目是一个基于 **FastAPI + React (Vite + Ant Design)** 的医学多模态对话 Demo，用于对比展示
**Qwen3.5-9B（基座）** 与 **G9-V-Med（微调后 checkpoint-49000）** 两个模型在医学场景下的表现差异。

---

## 当前运行状态（2026-04-27）

### 服务部署

整个 Demo 分布在 **两个 tmux 会话** 中运行：

**tmux `med-demo`** — 模型推理层 + 后端

| 窗口 | 名称 | 组件 | GPU | 端口 | 说明 |
|------|------|------|-----|------|------|
| 0 | `vllm-base` | vLLM — Qwen3.5-9B（基座） | GPU 4 | 8100 | 基座模型推理引擎 |
| 1 | `vllm-ft` | vLLM — G9-V-Med (0417-49000) | GPU 5 | 8102 | 微调模型推理引擎 |
| 2 | `backend` | FastAPI 后端 (serve_vllm.py) | — | 8000 | 转发前端请求到对应 vLLM |

**tmux `med-display-backend`** — 前端

| 窗口 | 名称 | 组件 | 端口 | 说明 |
|------|------|------|------|------|
| 2 | `frontend` | Vite 前端 dev server | 5173 | React 页面 |

请求链路：`用户浏览器 (:5173)` → `FastAPI 后端 (:8000)` → `vLLM-base (:8100)` 或 `vLLM-ft (:8102)`

RAG 实验版使用独立前端端口 `5177`，通过 `npm run dev:rag` 启动。5173 原版入口不启用 RAG UI，不受实验功能影响。

### 访问地址

- **主前端页面**: `http://10.31.112.13:5173/`
- **RAG 实验页面**: `http://10.31.112.13:5177/`
- **对比页面**: `http://10.31.112.13:8000/compare`
- **API 文档**: `http://10.31.112.13:8000/docs`

### Demo 数据

前端左侧历史栏展示 **26 个精选 demo**，分 6 个类别，全部使用 G9-V-Med 模型生成：

#### 选择题类（14 个，来自评测数据集）

**文本选择题（5 个）** — 原始评测 prompt 含 `\boxed{}` 格式指令：
1. `[DEMO] [文本] 外胚间充质来源辨析` — 基础医学知识 (MMLU)
2. `[DEMO] [文本] 统计显著性证据解读` — 循证医学判断 (PubMedQA)
3. `[DEMO] [文本] 导管术后胆固醇栓塞综合征` — 临床诊断推理 (MedQA_USMLE)
4. `[DEMO] [文本] 胎粪污染后的产科急诊处置` — 中文临床考试 (CMExam)
5. `[DEMO] [文本] II型呼吸衰竭机制辨析` — 中文执业医师 (MedQA_MCMLE)

**多模态选择题（9 个）** — GMAI-MMBench 等数据集：
1. `[DEMO] [多模态] 胸片实变判断` — 胸部X光
2. `[DEMO] [多模态] 内镜Barrett食管识别` — 消化内科
3. `[DEMO] [多模态] 眼底糖尿病视网膜病变` — 眼科
4. `[DEMO] [多模态] X光骨折识别` — 骨科
5. `[DEMO] [多模态] 皮肤镜病变模式识别` — 皮肤科
6. `[DEMO] [多模态] 阻生牙拔除评估` — 口腔科 (2张图)
7. `[DEMO] [多模态] 口腔扁平苔藓判断` — 口腔科 (1张图)
8. `[DEMO] [多模态] CT肋骨骨折判断` — 骨科 CT
9. `[DEMO] [多模态] MRI膝关节骨折识别` — 运动医学 MRI

多模态 2-5, 8-9 选自 GMAI-MMBench 评测数据集，筛选条件：G9-V-Med 答对 + 基座答错。
多模态 6-7 来自临床口腔影像备份数据。

#### 开放式任务类（12 个，非选择题，更贴近实际应用场景）

**报告生成（3 个）** — 来自 IU-XRAY 胸片报告生成评测，模型直接生成 Findings + Impression：
1. `[DEMO] [报告生成] 肺部钙化肉芽肿与过度充气` — 识别钙化结节和肺过度充气
2. `[DEMO] [报告生成] 双肺钙化灶与肺气肿` — 多发钙化灶+肺气肿
3. `[DEMO] [报告生成] 肺气肿伴钙化肉芽肿` — 3张图，肺气肿+钙化肉芽肿

> 筛选标准：G9-V-Med 报告覆盖了 GT 中更多关键临床发现（如钙化灶、肺气肿），基座遗漏。
> 图片来源：`/local_data/work/MedEvalKit/datas/IU_XRAY/images/`
> 评测结果：`/local_data/work/MedEvalKit/eval_results/0417-49000-full/IU_XRAY/results.json`

**病理问答（3 个）** — 来自 PATH_VQA 开放式问答，模型给出病理诊断：
1. `[DEMO] [病理问答] 甲状腺髓样癌淀粉样沉积` — GT: amyloid, G9-V-Med 正确/基座错误
2. `[DEMO] [病理问答] 尤文肉瘤病理识别` — GT: Ewing sarcoma, G9-V-Med 正确/基座错误
3. `[DEMO] [病理问答] 新生儿肾上腺出血分析` — GT: acute adrenal insufficiency, G9-V-Med 正确/基座错误

> 筛选标准：open-ended (非 yes/no)，G9-V-Med exact match 正确，基座错误。
> 图片来源：PATH_VQA test parquet (`/local_data/work/MedEvalKit/datas/PATH_VQA/data/test-*.parquet`)
> 评测结果：`/local_data/work/MedEvalKit/eval_results/0417-49000-full/PATH_VQA/results.json`

**临床推理（3 个）** — 来自 DiagnosisArena 长病例，去掉选项后开放式推理诊断：
1. `[DEMO] [临床推理] 儿童进行性皮肤硬化诊断` — 最终诊断: Segmental stiff skin syndrome
2. `[DEMO] [临床推理] 反复皮肤溃疡的疑难诊断` — 最终诊断: Metastatic Crohn disease
3. `[DEMO] [临床推理] 免疫治疗后皮肌炎鉴别` — 最终诊断: Drug-induced dermatomyositis

> 筛选标准：G9-V-Med 在原始 MCQ 评测中答对，基座答错；demo 中移除选项，展示模型的开放式临床推理。
> 评测结果：`/local_data/work/MedEvalKit/eval_results/0417-49000-full/DiagnosisArena/results.json`

**临床考试（3 个）** — 来自 CMExam 中文医学考试题，去掉选项后开放式问答：
1. `[DEMO] [临床考试] 急性肾小球肾炎诊治` — 儿科肾脏病，限盐+补体 C3
2. `[DEMO] [临床考试] 系统性红斑狼疮鉴别` — 风湿免疫科，三系减低+狼疮肾
3. `[DEMO] [临床考试] 反复尿路感染诊断` — 泌尿科，变形杆菌+上尿路感染

> 筛选标准：G9-V-Med 在原始 MCQ 评测中答对，基座答错；demo 中移除选项，要求模型给出诊断分析和治疗建议。
> 评测结果：`/local_data/work/MedEvalKit/eval_results/0417-49000-full/CMExam/results.json`

---

## 项目结构

```text
med-integration-301/
├── serve_vllm.py                  # [主后端] FastAPI + vLLM 代理，所有 API 端点
├── serve.py                       # [备用后端] HuggingFace 直连推理（不用于 demo）
├── model_config.py                # [模型配置] 路径、采样参数、max_tokens
├── start_demo.sh                  # [部署脚本] tmux 一键启动 2 个 vLLM + 后端
├── seed_frontend_demo_sessions.py # [数据灌库] 直写 SQLite 灌入 demo 会话
├── run_eval_cases.py              # [批量评测] 10 题 × 2 模型 = 20 组评测
├── compare.html                   # [对比页面] 静态 HTML，Qwen3.5-9B vs G9-V-Med
├── chat_history.db                # [数据库] SQLite 存储会话、消息、翻译缓存
├── requirements.txt               # [依赖] Python 包清单
├── docs/
│   └── assets/case_images/        # GMAI-MMBench 评测图片
├── runtime_logs/vllm/             # vLLM 进程日志
└── g9v_med/                       # [前端] React + Vite + Ant Design
    ├── src/
    │   ├── App.jsx                # 主应用组件（所有前端逻辑）
    │   ├── main.jsx
    │   └── index.css
    ├── vite.config.js
    └── package.json
```

---

## 快速启动

### 方式一：tmux 一键部署（推荐）

```bash
cd /local_data/huojianfan/med-integration-301
bash start_demo.sh
```

这会创建 tmux 会话 `med-demo`，包含三个窗口：
- `vllm-base`: GPU 4 上启动 Qwen3.5-9B (端口 8100)
- `vllm-ft`: GPU 5 上启动 G9-V-Med (端口 8102)
- `backend`: 等待 60s 后启动 FastAPI (端口 8000)

之后需单独启动前端 dev server：

```bash
cd g9v_med && npm run dev -- --host
```

### 方式二：手动分步启动

```bash
# 1. GPU 4 启动 Qwen3.5-9B
CUDA_VISIBLE_DEVICES=4 /root/miniconda3/envs/Med_display/bin/python3 \
  -m vllm.entrypoints.openai.api_server \
  --model /local_data/work/MedEvalKit/Med_model/Qwen3.5-9B \
  --port 8100 --tensor-parallel-size 1 --max-model-len 32768 \
  --gpu-memory-utilization 0.85 --trust-remote-code --reasoning-parser qwen3

# 2. GPU 5 启动 G9-V-Med
CUDA_VISIBLE_DEVICES=5 /root/miniconda3/envs/Med_display/bin/python3 \
  -m vllm.entrypoints.openai.api_server \
  --model /local_data/work/MedEvalKit/Med_model/0417-49000 \
  --port 8102 --tensor-parallel-size 1 --max-model-len 32768 \
  --gpu-memory-utilization 0.85 --trust-remote-code --reasoning-parser qwen3

# 3. 启动 FastAPI 后端
cd /local_data/huojianfan/med-integration-301
VLLM_PORT=8100 VLLM_49000_PORT=8102 VLLM_GPUS=4 \
  /root/miniconda3/envs/Med_display/bin/python3 serve_vllm.py

# 4. 启动前端
cd g9v_med && npm run dev -- --host
```

### 灌入 Demo 数据

Demo 数据分为两部分灌入：

**第一部分：选择题（`seed_frontend_demo_sessions.py` 处理）**

```bash
/root/miniconda3/envs/Med_display/bin/python3 seed_frontend_demo_sessions.py
```

该脚本会处理 `TEXT_INDICES` 中的 5 个文本题和 `MM_CASES` 中的多模态题。
参数：`temperature=0, top_p=0.001, max_tokens=4096, seed=42, enable_thinking=False`

> 注意：口腔题（阻生牙、扁平苔藓）和外伤题（CT肋骨、MRI膝关节）需要单独灌入。

**第二部分：开放式任务（需单独灌入）**

开放式 demo（报告生成、病理问答、临床推理、临床考试）通过独立 Python 脚本灌入，
不在 `seed_frontend_demo_sessions.py` 中管理。灌入流程：

1. 从评测结果 JSON 中提取 response（报告生成、病理问答使用已有评测输出）
2. 或去掉选项后重新跑开放式推理（临床推理、临床考试）
3. 从对应数据集提取图片（IU-XRAY 磁盘文件、PATH_VQA parquet）
4. 直写 SQLite 插入 sessions + messages
5. 预翻译英文内容到 translation_cache

详细示例代码参见下方"如何添加开放式 demo"章节。

---

## 关键配置参数

### 模型推理参数

| 参数 | Demo 灌库值 | 前端默认值 | 说明 |
|------|------------|-----------|------|
| `temperature` | 0 | 0.7（可在前端高级设置中改为 0） | 0 = greedy decoding，完全确定性 |
| `top_p` | 0.001 | 0.8 | |
| `max_tokens` | 4096 | 4096 (后端 recommended_max_tokens) | 已统一 |
| `seed` | 42 | 42（前端自动发送） | 保证可复现 |
| `enable_think` | false | false | Qwen3.5 思考模式关闭 |
| `use_system_prompt` | false | 可切换 | Demo 不使用系统提示词 |
| `repetition_penalty` | 1.0 | 1.0 | |

### 可复现性说明

- 前端已默认附带 `seed=42`，所以即使 `temperature=0.7`，同一 prompt 多次提交也会得到**完全相同**的输出
- 如果在前端高级设置中将 `temperature` 改为 0，则与 demo 灌库完全一致（greedy decoding）
- 经过 3 次重复测试验证，`temperature=0.7 + seed=42` 和 `temperature=0 + seed=42` 都能保证输出 MD5 完全一致
- **但注意**：demo 的回答是用原始评测 prompt（含 `\boxed{}` 格式指令后缀）生成的简短答案，而新对话用的是去除后缀的展示 prompt，所以**输出格式会不同**（新对话会给出详细分析），核心答案一致

### 环境变量

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `SERVE_PORT` | 8000 | FastAPI 后端端口 |
| `VLLM_PORT` | 8100 | Qwen3.5-9B vLLM 端口 |
| `VLLM_49000_PORT` | 8102 | G9-V-Med vLLM 端口 |
| `VLLM_GPUS` | 6,7 | 默认托管 GPU（start_demo.sh 覆盖为 4） |
| `DEMO_DEFAULT_MODEL` | Qwen3.5-9B | 后端默认预热模型 |
| `VLLM_PYTHON` | python3 | vLLM 启动用 Python 解释器 |
| `SQLITE_BUSY_TIMEOUT_MS` | 5000 | SQLite 忙等超时 |

---

## 前端功能说明

### 主页面 (`http://10.31.112.13:5173/`)

- **左侧历史栏**：展示 `[DEMO]` 和 `[CHAT]` 前缀的会话，过滤掉旧的评测会话
- **新对话按钮**：创建 `[CHAT]` 前缀的新会话，可自由选择模型提问
- **模型选择**：前端只展示 `Qwen3.5-9B` 和 `G9-V-Med` 两个模型
- **模型名映射**：内部 key `G9-V-Med-0417-49000` 显示为 `G9-V-Med`
- **高级参数**：展开后可调节 temperature、top_p、max_tokens 等
- **`\boxed{}` 处理**：模型输出中的 `\boxed{A}` 会渲染为加粗 **A**
- **Markdown 加粗修正**：自动修复模型输出中 `** text**`（`**` 后多余空格）导致加粗失效的问题
- **翻译功能**：英文题目和回答下方自动展示中文翻译（从数据库缓存读取，不做实时翻译）
- **Markdown 渲染**：回答和翻译都支持 Markdown 格式（加粗、列表、标题等）
- **CJK 加粗兼容**：修复 `**中文）**` 等 CJK 字符紧跟闭合 `**` 时加粗解析失败的问题

### 对比页面 (`http://10.31.112.13:8000/compare`)

- 静态 HTML 页面，无需 Vite
- 左右两栏分别展示 Qwen3.5-9B 和 G9-V-Med 的输出
- 包含分析说明，解释 G9-V-Med 为何优于基座
- 支持 re-run 功能

---

## 数据库结构

SQLite 文件：`chat_history.db`，启用 WAL 模式。

### sessions 表

| 字段 | 类型 | 说明 |
|------|------|------|
| id | TEXT PK | UUID |
| title | TEXT | 会话标题，`[DEMO]`/`[CHAT]` 前缀 |
| created_at | TIMESTAMP | 创建时间 |

### messages 表

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增 |
| session_id | TEXT FK | 关联 sessions.id |
| role | TEXT | `user` / `assistant` |
| content | TEXT | 消息内容 |
| images_json | TEXT | Base64 图片数组的 JSON（可为 NULL） |
| model | TEXT | 使用的模型名 |
| use_system_prompt | INTEGER | 0/1 |
| enable_think | INTEGER | 0/1 |
| created_at | TIMESTAMP | |

### translation_cache 表

| 字段 | 类型 | 说明 |
|------|------|------|
| text_hash | TEXT PK | SHA256(source_text) |
| source_text | TEXT | 原始英文文本 |
| translation | TEXT | 中文翻译 |
| created_at | TIMESTAMP | |
| updated_at | TIMESTAMP | |

翻译由 Qwen3.5-9B 模型生成，通过 `/translate` API 或批量预翻译脚本写入缓存。
前端只读取缓存，不做实时翻译。

---

## API 端点

| 方法 | 路径 | 说明 |
|------|------|------|
| `POST` | `/chat` | 发消息（支持流式，seed/temperature/max_tokens 等参数） |
| `GET` | `/sessions` | 获取会话列表（含 has_images 字段） |
| `GET` | `/history/{id}` | 获取会话消息（自动附带翻译缓存） |
| `DELETE` | `/session/{id}` | 删除会话 |
| `PUT` | `/session/{id}/rename` | 重命名会话 |
| `GET` | `/models` | 模型列表与推荐参数 |
| `POST` | `/models/load` | 切换/预热模型 |
| `GET` | `/vllm/status` | vLLM 运行状态 |
| `POST` | `/translate` | 翻译接口（写入缓存） |
| `POST` | `/rerun-case` | 重新运行评测题 |
| `GET` | `/eval/cases` | 获取评测题列表与结果 |
| `GET` | `/compare` | 对比页面（静态 HTML） |

---

## 常见操作指南

### 如何添加新的文本 demo

1. 编辑 `run_eval_cases.py` 中的 `CASES` 列表，添加新题目
2. 在 `seed_frontend_demo_sessions.py` 中的 `TEXT_INDICES` 和 `TEXT_TITLES` 中添加索引
3. 运行灌库脚本：
   ```bash
   /root/miniconda3/envs/Med_display/bin/python3 seed_frontend_demo_sessions.py
   ```

### 如何添加新的多模态 demo

**方式一：从备份数据库取图**（如口腔科题）

```python
# 直接用 Python 脚本写入 SQLite
import sqlite3, json, uuid
from datetime import datetime
from openai import OpenAI

client = OpenAI(api_key='EMPTY', base_url='http://127.0.0.1:8102/v1', timeout=600)

# 1. 从备份库获取原始图片和 prompt
backup = sqlite3.connect('/local_data/medical/models/chat_history.db.bak')
cur = backup.cursor()
cur.execute("SELECT content, images_json FROM messages WHERE session_id=? AND role='user' LIMIT 1",
            ('source-session-uuid-here',))
original_prompt, images_json = cur.fetchone()
images = json.loads(images_json) if images_json else []
backup.close()

# 2. 调用 G9-V-Med 推理
content_parts = []
for b64 in images:
    url = b64 if b64.startswith('data:') else f'data:image/jpeg;base64,{b64}'
    content_parts.append({'type': 'image_url', 'image_url': {'url': url}})
content_parts.append({'type': 'text', 'text': original_prompt})

resp = client.chat.completions.create(
    model='/local_data/work/MedEvalKit/Med_model/0417-49000',
    messages=[{'role': 'user', 'content': content_parts}],
    temperature=0, top_p=0.001, max_tokens=4096, seed=42,
    extra_body={'repetition_penalty': 1.0, 'chat_template_kwargs': {'enable_thinking': False}},
)
response = resp.choices[0].message.content

# 3. 写入 chat_history.db
conn = sqlite3.connect('chat_history.db')
sid = str(uuid.uuid4())
now = datetime.now().isoformat()
conn.execute("INSERT INTO sessions (id, title, created_at) VALUES (?, ?, ?)",
             (sid, '[DEMO] [多模态] 你的标题', now))
conn.execute(
    "INSERT INTO messages (session_id, role, content, images_json, model, use_system_prompt, enable_think, created_at) "
    "VALUES (?, ?, ?, ?, ?, 0, 0, ?)",
    (sid, 'user', '简化后的展示 prompt', json.dumps(images), 'G9-V-Med-0417-49000', now))
conn.execute(
    "INSERT INTO messages (session_id, role, content, images_json, model, use_system_prompt, enable_think, created_at) "
    "VALUES (?, ?, ?, ?, ?, 0, 0, ?)",
    (sid, 'assistant', response, None, 'G9-V-Med-0417-49000', now))
conn.commit()
conn.close()
```

**方式二：从 GMAI-MMBench 评测数据选题**

1. 评测结果：`/local_data/work/MedEvalKit/eval_results/0417-49000-full/GMAI-MMBench/results.json`（G9-V-Med）和 `.../Qwen3.5-9B-base-aligned/GMAI-MMBench/results.json`（基座）
2. 筛选条件：G9-V-Med `correct=true` 且基座 `correct=false`
3. 原始 TSV：`/local_data/work/MedEvalKit/datas/GMAI_MMBench/GMAI_mm_bench_VAL.tsv`
4. 从 TSV 中按 `index` 列匹配，提取 `image` 列的 Base64 图片
5. 注意：存入 DB 时需加 `data:image/png;base64,` 前缀，否则前端无法渲染

### 如何添加开放式 demo

开放式任务涉及 4 类不同的数据源和处理方式：

**报告生成（IU-XRAY）**：直接使用已有评测结果的 response

```python
import json, os, base64
# 评测结果包含完整的 model response
ft_path = '/local_data/work/MedEvalKit/eval_results/0417-49000-full/IU_XRAY/results.json'
with open(ft_path) as f: ft_data = json.load(f)
# 图片在磁盘上
img_dir = '/local_data/work/MedEvalKit/datas/IU_XRAY/images'
item = ft_data[58]  # 选择某个 index
images = item['image']  # 如 ['CXR1791_IM-0524-1001.png', ...]
for img_name in images:
    with open(os.path.join(img_dir, img_name), 'rb') as f:
        b64 = base64.b64encode(f.read()).decode()
    # 存入 DB 时加前缀: f'data:image/png;base64,{b64}'
response = item['response']  # 直接使用评测输出
```

**病理问答（PATH_VQA）**：从 parquet 提取图片 + 使用评测 response

```python
import pandas as pd
dfs = []
for f in sorted(os.listdir('/local_data/work/MedEvalKit/datas/PATH_VQA/data')):
    if f.startswith('test') and f.endswith('.parquet'):
        dfs.append(pd.read_parquet(f'/local_data/work/MedEvalKit/datas/PATH_VQA/data/{f}'))
df = pd.concat(dfs, ignore_index=True)
row = df.iloc[2602]  # 按 index 取行
img_bytes = row['image']['bytes']
b64 = base64.b64encode(img_bytes).decode()
```

**临床推理 / 考试（DiagnosisArena / CMExam）**：去掉选项后重新跑推理

```python
# 从评测结果取原始 question，移除选项部分
item = ft_data[6]  # DiagnosisArena index
q = item['question']
if '\nA.' in q:
    q = q[:q.index('\nA.')].strip()
# 加开放式引导语
open_prompt = q + '\n\nBased on the clinical presentation, provide your diagnosis and reasoning.'
# 调用 G9-V-Med 推理
response = run_inference(open_prompt)  # temperature=0, seed=42
```

### 如何预翻译英文内容

翻译缓存在 `translation_cache` 表中。前端只读缓存不做实时翻译，所以新增英文 demo 后需要预翻译：

```python
import sqlite3, hashlib
from datetime import datetime
from openai import OpenAI

client = OpenAI(api_key='EMPTY', base_url='http://127.0.0.1:8100/v1', timeout=120)
conn = sqlite3.connect('chat_history.db')

def translate_and_cache(text):
    resp = client.chat.completions.create(
        model='/local_data/work/MedEvalKit/Med_model/Qwen3.5-9B',
        messages=[
            {"role": "system", "content": "你是一个专业的医学翻译...将下面的英文翻译为中文，保留专业术语。"},
            {"role": "user", "content": text}
        ],
        temperature=0, max_tokens=4096,
    )
    translation = resp.choices[0].message.content.strip()
    text_hash = hashlib.sha256(text.strip().encode()).hexdigest()
    now = datetime.now().isoformat()
    conn.execute(
        "INSERT INTO translation_cache (text_hash, source_text, translation, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?) ON CONFLICT(text_hash) DO UPDATE SET translation=excluded.translation, updated_at=excluded.updated_at",
        (text_hash, text.strip(), translation, now, now))
    conn.commit()
    return translation

# 对需要翻译的文本调用 translate_and_cache(text)
```

### 如何修改 max_tokens

需要同时改两处才能前后端一致：

1. **`serve_vllm.py`** — MODELS 字典中对应模型的 `recommended_max_tokens` 和 `recommended_max_tokens_think`
2. **`model_config.py`** — 对应模型的 `recommended_max_tokens`（如果使用 serve.py 备用后端）

修改后需重启 FastAPI 后端：
```bash
# 在 tmux med-demo:backend 窗口按 Ctrl+C，然后重启
tmux send-keys -t med-demo:backend C-c
tmux send-keys -t med-demo:backend "cd /local_data/huojianfan/med-integration-301 && /root/miniconda3/envs/Med_display/bin/python3 serve_vllm.py" Enter
```

### 如何修改前端默认参数

编辑 `g9v_med/src/App.jsx`：

- **默认 temperature**: 搜索 `FALLBACK_INSTRUCT_PRESET`，修改 `temperature` 字段
- **默认 seed**: 搜索 `formData.append('seed'`，当前固定为 42
- **模型名映射**: 搜索 `MODEL_NAME_ALIAS`，修改显示名
- **模型过滤**: 搜索 `fetchAvailableModels`，修改前端展示的模型列表

前端使用 Vite hot reload，修改后自动生效无需重启。

### 如何重启整个服务

```bash
# 方式一：杀掉整个 tmux 会话并重新部署
tmux kill-session -t med-demo
bash start_demo.sh

# 方式二：只重启后端（不影响 vLLM）
tmux send-keys -t med-demo:backend C-c
sleep 2
tmux send-keys -t med-demo:backend \
  "cd /local_data/huojianfan/med-integration-301 && /root/miniconda3/envs/Med_display/bin/python3 serve_vllm.py" Enter

# 方式三：只重启某个 vLLM
tmux send-keys -t med-demo:vllm-base C-c
sleep 2
tmux send-keys -t med-demo:vllm-base \
  "CUDA_VISIBLE_DEVICES=4 /root/miniconda3/envs/Med_display/bin/python3 -m vllm.entrypoints.openai.api_server \
  --model /local_data/work/MedEvalKit/Med_model/Qwen3.5-9B \
  --port 8100 --tensor-parallel-size 1 --max-model-len 32768 \
  --gpu-memory-utilization 0.85 --trust-remote-code --reasoning-parser qwen3" Enter
```

### 查看 tmux 状态

项目运行在两个 tmux 会话中，前缀键为 `Ctrl+B`：

```bash
# 进入模型推理 + 后端（med-demo）
tmux attach -t med-demo
# Ctrl+B 然后按 0 → vllm-base (Qwen3.5-9B)
# Ctrl+B 然后按 1 → vllm-ft (G9-V-Med)
# Ctrl+B 然后按 2 → backend (FastAPI)
# Ctrl+B 然后按 d → 安全退出（不关闭进程）

# 进入前端（med-display-backend）
tmux attach -t med-display-backend
# Ctrl+B 然后按 2 → frontend (Vite dev server)
# Ctrl+B 然后按 d → 安全退出
```

> **注意**：在 tmux 内不要按 `Ctrl+C`，那会中断当前窗口的程序。要退出 tmux 请用 `Ctrl+B` 再按 `d`。

不进入 tmux 也可以查看各窗口输出：

```bash
tmux capture-pane -t med-demo:0 -p | tail -20   # 看 vllm-base
tmux capture-pane -t med-demo:1 -p | tail -20   # 看 vllm-ft
tmux capture-pane -t med-demo:2 -p | tail -20   # 看 backend
```

---

## 关键文件速查

| 需求 | 修改哪个文件 |
|------|------------|
| 模型路径/端口 | `serve_vllm.py` → `VLLM_MODEL_SPECS` 和 `MODELS` 字典 |
| 模型采样参数 | `serve_vllm.py` → `QWEN35_INSTRUCT_PRESET` |
| 模型 max_tokens | `serve_vllm.py` → `ModelEndpoint` 的 `recommended_max_tokens` |
| 模型显示名 | `serve_vllm.py` → `MODEL_DISPLAY_NAME_OVERRIDES` |
| 评测题库 | `run_eval_cases.py` → `CASES` 列表 |
| Demo 灌库 | `seed_frontend_demo_sessions.py` → `TEXT_INDICES` / `MM_CASES` |
| 前端 UI 逻辑 | `g9v_med/src/App.jsx` |
| 前端默认参数 | `g9v_med/src/App.jsx` → `FALLBACK_INSTRUCT_PRESET` |
| 前端 API 代理 | `g9v_med/vite.config.js` |
| tmux 部署命令 | `start_demo.sh` |
| 对比页面 | `compare.html` |

---

## 数据来源

| 数据 | 路径/来源 |
|------|----------|
| Qwen3.5-9B 基座模型 | `/local_data/work/MedEvalKit/Med_model/Qwen3.5-9B` |
| G9-V-Med 微调模型 | `/local_data/work/MedEvalKit/Med_model/0417-49000` (checkpoint-49000) |
| 评测分析文档 | `/local_data/work/MedEvalKit/docs/49000_vs_base_十类任务典型案例.md` |
| GMAI-MMBench 图片/数据 | `docs/assets/case_images/` + `/local_data/work/MedEvalKit/datas/GMAI_MMBench/GMAI_mm_bench_VAL.tsv` |
| IU-XRAY 图片 | `/local_data/work/MedEvalKit/datas/IU_XRAY/images/` |
| PATH_VQA 图片 | `/local_data/work/MedEvalKit/datas/PATH_VQA/data/test-*.parquet`（image 列含 bytes） |
| IU-XRAY 评测结果 | `/local_data/work/MedEvalKit/eval_results/0417-49000-full/IU_XRAY/results.json` |
| PATH_VQA 评测结果 | `/local_data/work/MedEvalKit/eval_results/0417-49000-full/PATH_VQA/results.json` |
| DiagnosisArena 评测结果 | `/local_data/work/MedEvalKit/eval_results/0417-49000-full/DiagnosisArena/results.json` |
| CMExam 评测结果 | `/local_data/work/MedEvalKit/eval_results/0417-49000-full/CMExam/results.json` |
| GMAI-MMBench 评测结果 | `/local_data/work/MedEvalKit/eval_results/0417-49000-full/GMAI-MMBench/results.json` |
| 基座评测结果（对比用） | `/local_data/work/MedEvalKit/eval_results/Qwen3.5-9B/` 下各子目录 |
| 口腔科图片备份 | `/local_data/medical/models/chat_history.db.bak` |
| Python 环境 | `/root/miniconda3/envs/Med_display/` |

---

## 常见问题

### Q1: 前端页面打不开

- 检查 Vite dev server 是否在运行：`tmux attach -t med-display-backend`
- 确认端口 5173 可访问
- 如果只有 8000 端口可用，可以直接访问 `http://host:8000/compare` 使用对比页面

### Q2: 模型无响应

1. 检查 vLLM 是否健康：`curl http://127.0.0.1:8100/v1/models` 和 `curl http://127.0.0.1:8102/v1/models`
2. 检查后端状态：`curl http://127.0.0.1:8000/vllm/status`
3. 查看 tmux 日志：`tmux attach -t med-demo` 并切换到对应窗口

### Q3: 翻译没有显示

- 前端只从 `translation_cache` 表读取预翻译内容，不做实时翻译
- 新增英文 demo 后需要手动预翻译并写入缓存
- 检查缓存：`sqlite3 chat_history.db "SELECT COUNT(*) FROM translation_cache"`

### Q4: 新对话的答案和 demo 不一样

- **选择题 demo** 的回答用含 `\boxed{}` 指令的评测 prompt 生成，格式简短；新对话用展示 prompt 会生成详细分析
- **开放式 demo**（报告生成/病理问答/临床推理/考试）的回答本身就是详细的，新对话结果应该一致
- 核心：同一 prompt + `seed=42` 保证输出完全确定性

### Q5: 开放式 demo 如何验证模型表现好

- **报告生成**：比较 GT findings 中的关键词命中数，G9-V-Med 覆盖更多（如钙化灶、肺气肿）
- **病理问答**：使用 exact match，G9-V-Med 正确而基座错误
- **临床推理/考试**：原始评测中 G9-V-Med 选择了正确答案，基座选错；开放式 demo 展示模型的推理过程

### Q6: GPU 资源占用

当前占用 GPU 4 和 GPU 5，各约 70GB 显存。如需释放：
```bash
tmux kill-session -t med-demo
```

---

## 更新日志

### 2026-04-27

- **修复 Markdown 加粗渲染**：模型输出中偶尔出现 `** text**`（开头 `**` 后多空格）的异常格式，导致前端无法渲染加粗。在 `replaceBoxedWithBold` 函数中添加安全正则修正，自动去除 `**` 内部的多余空格，不影响正常加粗文本
  - 典型案例：`** tertiary injury（第三次损伤）**` → `**tertiary injury（第三次损伤）**`
  - 正则方案：仅在 `**` 位于行首/空白符之后（开头修正）或之前为空白符/行尾（结尾修正）时才触发，避免误修改 `**bold** **bold2**` 等正常模式

### 2026-04-26

- **新增 12 个开放式 demo**（共 26 个），涵盖报告生成（IU-XRAY）、病理问答（PATH_VQA）、临床推理（DiagnosisArena）、临床考试（CMExam）四类非选择题任务
- **新增 CT/MRI 外伤多模态 demo**（肋骨骨折 CT、膝关节骨折 MRI）
- **新增口腔科多模态 demo**（阻生牙拔除评估、口腔扁平苔藓判断）
- **替换多模态 demo**：从全口腔科替换为多科室覆盖（消化、眼科、骨科、皮肤科）
- **去除用户 prompt 中的评测指令后缀**（`Answer with the option's letter...` 和中文对应内容）
- **翻译改为纯缓存模式**：停止实时翻译，全部使用预翻译缓存，提升加载速度
- **模型重命名**：`49000` → `G9-V-Med`
- **max_tokens 统一**：前后端均为 4096
- **seed 固定为 42**：确保可复现性
- **CJK 加粗兼容修复**：解决 `**text）**中文` 格式加粗解析失败问题
- **翻译内容 Markdown 渲染**：中文翻译也支持加粗、列表等格式
