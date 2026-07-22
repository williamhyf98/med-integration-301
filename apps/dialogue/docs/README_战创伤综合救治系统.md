# 战创伤多模态智能分级救治系统 · 说明（战创智链 / TraumaChain）

> 面向战创伤分级救治的多模态大模型智能辅助决策系统：**多模态感知 → 结构化处置 → 分诊后送 → 全链路流转**，并配套严谨的 Rubric v3 评测体系。
> 命名建议：**战创智链（TraumaChain）**——"链"寓意分级救治链 / 多阶段流转链 / 数据-训练-评测闭环链（命名待最终确认）。
> 归属：`/local_data/huojianfan/med-integration-301`，启元实验室「九格」多模态医学方向。

---

## 一、系统全貌（三大支柱）

| 支柱 | 内容 | 主要载体 |
|---|---|---|
| ① 业务主线 | 《战伤救治规则(2024)》分级救治：Ⅰ战现场急救→Ⅱ早期救治→Ⅲ专科治疗→Ⅳ康复；同一伤员五场景流转 | `docs/战伤救治业务流程.md` |
| ② 系统能力 | 多模态感知 → 五段结构化处置 → 分诊/后送；分析过程可视化、多场景瀑布流、模型对比 | `g9v_med/src/WarTraumaDemo.jsx` |
| ③ 评测体系 | Rubric v3 三套评测（分类/单轮/串联）、六维度、区分度 | `战创伤评测体系总览.md`（chenchi 目录） |

一页综合说明幻灯片：`docs/war_trauma_overview.html`（本地浏览器打开，可导出 PDF/截图贴 PPT）。

---

## 二、访问与入口

- 演示页深链：`http://<host>:5173/?view=war-trauma`（或 5177 实验入口，效果一致）。
- 前端双入口（同一份代码 `g9v_med`，环境变量区分）：

| 端口 | 脚本 | 定位 | 任务 | 默认模型 |
|---|---|---|---|---|
| **5173** | `npm run dev`（`VITE_STABLE_DEMO=true`） | **稳定版** | 仅「健康问答 / 战创伤诊断」，隐藏 3D 影像画廊 | `0516-13000` |
| **5177** | `npm run dev:rag`（`VITE_ENABLE_RAG_DEMO=true`） | 实验版（全功能，含 RAG/深度搜索） | 全部任务 | `9B-burn-continue` |
| 5176 | `npm run dev:antafu` | 模型对比入口（Antafu，未常开） | — | — |
| — | `npm run dev:full` | 完整版（不精简，本地调试用） | 全部 | `G9-V-Med-0417-49000` |

后端：`serve_vllm.py`（端口 **8000**），前端 `/api` 代理到它；vLLM 由后端托管，GPU 池 `VLLM_GPUS=4,5`。

---

## 三、演示系统（WarTraumaDemo）

入口 `?view=war-trauma`，右上角三视图切换：

1. **分析过程**（默认）：多模态感知时间线——接收输入 → 逐模态感知（创面图缩略图 + 扫描动画 + 流式判读，结束后折叠只留结论）→ 多模态融合推理；其后直接暴露状态条/立即处置/评估分析。
2. **决策视图**：顶部分诊状态条（伤标 + 后送优先级 + 去向）→ 立即处置大卡（MARCH/ABCDE）→ 证据链表格 → 评估分析（markdown 五段）。
3. **模型对比**：本方模型 vs GPT-5.5，**同一输入并行流式**，完成后并列 Rubric v3 六维度评分（本方≈90 vs GPT-5.5 63，领先 +27）。

其它特性：
- **分级救治阶梯条**：顶部按所选场景高亮当前救治级别（Ⅰ/Ⅱ/Ⅲ/Ⅳ），已流转阶梯标「✓ 已处置」。
- **多场景瀑布流**：同一伤员沿 伤员发生地→野战分类场→重伤救治组→手术组 流转，「进入下一场景」逐级归档为可折叠病例卡。
- **五段结构化输出**：一图像判读 / 二阶段流程处置(MARCH·START·ABCDE) / 三伤情特异处置 / 四分类·伤标·后送去向 / 五安全禁忌。
- **真实数据驱动**：演示回放真实样本（`wse_0000` 等），非手写假数据。
- 亮色主题、单主模态「创面照片」（与真实数据一致，心电/DR 为可选扩展）。

---

## 四、后端（serve_vllm.py，端口 8000）

- `POST /war-trauma/analyze`：SSE 编排——逐模态流式感知分析 → 结构化处置建议。
- `GET /task-modes`：任务模式注册表，含 `war_trauma_diag`（战创伤诊断）；system prompt 由 `_compose_system_prompt(base, task_mode)` 按任务追加不同 addon。
- `GET /models`：模型列表 + `default_model`（由 `DEMO_DEFAULT_MODEL` 决定，当前 `0516-13000`）。
- 模型 `0516-13000` 已注册（`VLLMModelSpec` + `ModelEndpoint`）。

启动/重启（tmux `med-3d:backend`）：
```bash
cd /local_data/huojianfan/med-integration-301
VLLM_GPUS=4,5 DEMO_DEFAULT_MODEL=0516-13000 M3D_SERVICE_URL=http://127.0.0.1:8200 \
  VLLM_PYTHON=/root/miniconda3/envs/Med_display/bin/python3 \
  /root/miniconda3/envs/Med_display/bin/python3 serve_vllm.py
```
前端稳定版重启：`cd g9v_med && npm run dev -- --host 0.0.0.0 --port 5173`。

---

## 五、数据与训练

- **真实训练/评测数据**：`/ultrafast_share/home/chenchi/wound_stage_eval_train_sft_promptlite_ct4`（1932 条 SFT + 1388 张创面图）。格式 `{messages, images}`，assistant 为固定五段输出。
- **前端演示数据**：`g9v_med/src/warTraumaMockData.js`（由真实数据抽取，`wse_0000` 三阶段 + 手术组样本）；真实创面图 `g9v_med/public/war_trauma/*`。
- **原始规范**：`docs/资料.docx` / `docs/资料.txt`（《战伤救治规则(2024)》全文）。

### Prompt / 输出规范 v2（`docs/war_trauma_prompt_v2.md`）
- 全部指令放 **user**（训练不支持 system prompt）；按阶段适配。
- 输出 = 自然语言五段 + **结构化摘要 JSON**（按阶段字段适配）。
- 去除图像判读的"训练自评句"。
- 第二段按阶段检查框架规整：**MARCH**（发生地/现场急救）、**START**（分类场）、**ABCDE**（重伤救治组）、围手术期、洗消。
- ⚠️ **prompt-lite 原则**：评测题面不泄露 MARCH/START 等流程名——框架化仅用于**训练 GT 与演示**，不可用于评测题面（否则泄题）。

### 数据处理脚本
- `docs/wse_sec2_reorg.py`：自动化把「二、阶段流程处置」各分项归整为「1. 按 X 方式进行处理」+ (a)(b)(c)… 子项（MARCH/START/ABCDE 自动识别、无损、仅改二段）。改脚本内 `SRC/OUT` 路径后运行。

---

## 六、评测体系（Rubric v3）

三套互补评测（详见 `战创伤评测体系总览.md`）：

| 评测 | 数据 | 考什么 |
|---|---|---|
| 独立分类 | 500 图 × 4 任务 | 读图识别 伤类/伤部/伤型/伤势 |
| 场景化单轮 | eval_v2 1054 场景 / 300 案例 | 单场景完整处置（六维度） |
| 串联 | 100 案例 × 5 阶段 | 全链路 + 错误传播 + 崩链门控 |

- 六维度：A 影像判读 / B 救治阶段与流程 / C 生命威胁优先级 / D 伤情特异处置 / E 分类后送交接 / F 安全禁忌。
- **单轮区分度**（满分 100）：RAG-GT ≈ 90 · gpt-5.5 63 · gemini-3.1 50 · qwen3.5-122b 49。
- **串联通关率**：gpt-5.5 50% ≫ gemini / qwen 0%；伤型/伤势为共性短板；收容处置组为弱模型软肋。

---

## 七、文件索引（docs/）

| 文件 | 内容 |
|---|---|
| `README_战创伤综合救治系统.md` | 本文件（总说明） |
| `战伤救治业务流程.md` | 分级救治业务流程梳理（据《战伤救治规则2024》） |
| `war_trauma_prompt_v2.md` | Prompt/输出 v2 规范（全 user + 结构化摘要 + 框架适配 + 二段重排） |
| `war_trauma_system_prompt.md` | 早期 system prompt 提炼（已被 v2 取代，保留统计依据） |
| `wse_sec2_reorg.py` | 二段阶段流程处置自动化重排脚本 |
| `war_trauma_overview.html` | 一页综合说明幻灯片（16:9） |
| `资料.docx` / `资料.txt` | 《战伤救治规则(2024)》原文 / 提取文本 |
| `changelog.md` / `todo.md` / `实验记录.md` | 变更日志 / 进度 / 实验记录 |

前端/后端源码：`g9v_med/src/WarTraumaDemo.jsx`、`g9v_med/src/warTraumaMockData.js`、`g9v_med/src/App.jsx`、`serve_vllm.py`。

---

## 八、快速开始

```bash
# 后端（若未运行）：tmux med-3d:backend 内
cd /local_data/huojianfan/med-integration-301
VLLM_GPUS=4,5 DEMO_DEFAULT_MODEL=0516-13000 M3D_SERVICE_URL=http://127.0.0.1:8200 \
  VLLM_PYTHON=/root/miniconda3/envs/Med_display/bin/python3 \
  /root/miniconda3/envs/Med_display/bin/python3 serve_vllm.py

# 前端稳定版（5173）
cd g9v_med && npm run dev -- --host 0.0.0.0 --port 5173

# 浏览器访问
#   演示：http://<host>:5173/?view=war-trauma
#   → 右上「分析过程 / 决策视图 / 模型对比」切换
```

> 免责声明：系统输出由 AI 模型生成，仅供辅助参考，不能替代专业医护判断。
