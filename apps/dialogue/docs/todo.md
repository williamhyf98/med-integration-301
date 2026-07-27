# med-integration-301 项目进度

## 当前状态

- **焦点（2026-07-26 更新）**：分支 `feat/dialogue-multisource-input` 已为 Dialogue 聊天接入独立多源附件摄取层：支持 CDA/XML、JSON/`.xml1`、TXT/Markdown、PDF、普通图片、DICOM、aECG XML/WFDB；新增“多源资料”多文件/文件夹上传、解析状态、受控预览、消息气泡附件快照与历史恢复；`/chat` 通过 `attachment_batch_ids` 从服务端 manifest 注入受限摘要。前端 build、Python 语法、功能/API 冒烟通过。**待办**：① 浏览器端真实文件/文件夹端到端验收；② 补附件删除/TTL、认证与所有权；③ Phase 2：WSI、超声 cine、扫描 PDF OCR、标准 ECG 图；④ 部署环境补 pytest 后重跑全套测试。
- **焦点（2026-07-14 更新）**：多源诊疗工作台前端可**查看病例原始数据**——CDA 报告全文查看 + DICOM 影像浏览（缩略图网格→大图→多帧超声滑块）。后端装 `pydicom`（Med_display），`GET /diagnosis/source-view` 与 `/diagnosis/dicom-frame`（帧→PNG，X光归一化/超声 JPEG 不二次转色）。X光胸片、超声彩色多普勒/灰阶均正确渲染。
- **焦点（2026-07-14 更新）**：多源诊疗工作台已对齐真实病例目录 4 大类（文书资料/检查报告/检验报告/医学影像）。支持①「📁 上传病例文件夹」（webkitdirectory，按目录归 4 类，DICOM 前端降级计数）②「🗂 加载服务器真实病例」（后端读 `/ultrafast_share/home/chenchi/data/cases`，CDA XML 解析、DICOM 计数降级）③单类上传。后端 `extract_cda_text`(HL7 CDA)+`/diagnosis/{cases,sample-case,parse-sources,generate-plan}`。真实病例 110000_01_01_0001 端到端出 9 小节方案。**待办**：浏览器人工验收文件夹上传/服务器病例交互；DICOM 像素解析（装 pydicom 提元数据/首帧）；检验指标级配对（当前项目名为代码、无参考范围，仅提结果值）。
- **焦点（2026-07-14 更新）**：新增「多源输入辅助诊疗智能体系统」三栏工作台（侧栏「多源辅助诊疗工作台」/ `?view=diagnosis`）——左多源资料、中分源摘要、右诊疗方案+RAG 证据；后端 `POST /diagnosis/generate-plan`（多源摘要+可选 RAG→122B 结构化方案）；内置 3 样例可离线演示。
- **焦点（2026-07-14 更新）**：修复多图「复用输入」（支持 blob/data URL）与 Think 思维链显示（兼容远端仅 `</think>` 无开标签格式）。
- **焦点（2026-07-13 更新）**：前端默认 Max Tokens=128K；切换任务模式时边栏 System Prompt 显示「基础 + 任务追加」的完整生效文本并可按任务保存覆盖。
- **焦点（2026-07-12 更新）**：问答前端默认模型改为远程 `122B-stage3-ckpt212`（`10.31.112.47:8000`）。前端启动慢的根因是 `preloadModel` 冷启动本机 GPU 模型（约 100s+），不是加载会话数据；默认改远程后 `/models/load` 约 10ms。后端 `DEMO_SKIP_MODEL_STARTUP=1` + `DEMO_DEFAULT_MODEL=122B`。
- **焦点（2026-07-03 更新）**：战创伤演示已**接入真实训练数据** `wound_stage_eval_train_sft_promptlite_ct4` 驱动——主模态「创面照片」（单模态，与数据一致）、真实五段输出（图像判读/阶段流程处置MARCH/伤情特异处置/分类伤标后送/安全禁忌）、真实伤标(红/黄/绿)与后送去向。演示回放同一伤员 `wse_0000` 沿 伤员发生地→野战分类场→重伤救治组→手术组 流转（真实创面图 + 真实模型输出）。数据文件 `g9v_med/src/warTraumaMockData.js` + 图 `g9v_med/public/war_trauma/`；抽取脚本 `/tmp/wse_extract.py`。**待办**：① 5177 纯视觉验收；② 这批工作区改动待 commit；③ 后端 `/war-trauma/analyze` 对齐真实五段做真机联调。
- **焦点（2026-07-01 历史）**：战创伤辅助演示系统（分支 `feature/war-trauma-assist-demo`）持续迭代。已提交 `f28043a`（版式重构+亮色）、`828e4b6`（分析过程视图+评估分析markdown）。当前形态（**同一伤员多场景流转瀑布流**）：顶部**《战伤救治规则(2024)》分级救治流程阶梯条**（体现流转进度：✓已处置/当前/未到）→ 已流转场景折叠卡（`rounds`）→「当前场景·N级救治·处置中」→ 输入（场景标注阶梯级）→「分析过程」视图（多模态感知时间线，结束整体折叠为结论摘要）/「决策视图」可切换 → 分诊状态条 → 立即处置大卡 → 评估分析（markdown 流式）→「进入下一场景：<下一场景>」/「新建伤员」按钮。同一伤员沿 伤员发生地(Ⅰ)→野战分类场(Ⅱ)→重伤救治组(Ⅱ)→手术组(Ⅲ) 流转。业务流程梳理见 `docs/战伤救治业务流程.md`（原文 `docs/资料.docx`）。**待办**：① 纯视觉人工验收（阶梯条/折叠/markdown/瀑布流）；② 分析过程视图+阶梯条+瀑布流这批工作区改动待 commit；③ 立即处置大卡与评估分析处置内容是否去重、历史病例卡详略。
- **焦点（2026-06-29 新增）**：新建分支 `feature/war-trauma-assist-demo`，上线**战创伤辅助演示系统**整页（前端 `WarTraumaDemo.jsx` + 后端 `POST /war-trauma/analyze`）。交互：当前场景（伤员发生地/野战分类场/重伤救治组/手术组）+ 情况描述 + 三模态输入（伤情图像/心电图/DR）→「模型分析」→ 逐模态流式感知分析（分析+结论，完成后折叠仅留结论）→ 结构化伤情评估与处置建议 6 卡片【MARCH评估/START分类/处置措施/后送建议/综合结论/风险提示】。已端到端联调通过（隔离 8001/GPU7/9B-burn-continue）。入口：5177 侧栏「战创伤辅助演示」或 `?view=war-trauma`。**待办**：① 重启线上 8000 加载新端点（当前 GPU4 近满，需空卡或把池指向空闲卡）；② 纯视觉人工验收整页交互与卡片渲染；③ 视需要做提示词/卡片样式微调、是否落库历史。
- **焦点（既有）**：3D 影像对话输入接口已形成**「体↔切片」双层展示 + M3D 最小推理闭环**。入口为 5177 输入区「3D 影像」按钮 + 框选选择器，支持真实上传（.nii/.nii.gz/.npy → `volume3d.py` 后端切片化 → 展示）；前端 `batch3d` 已可把上传 volume 的 `vid` 注入 `/chat`；后端 `/chat` 可转发到独立 `m3d_service.py`（8200）并返回 M3D-LaMed-Phi-3-4B 结果。独立画廊 `?view=gallery3d` 保留。M3D 服务已固化为一键脚本 `start_m3d_stack.sh`（8200+8000），前端通路端到端验收通过、历史上传可复用。**Photon 第二条路线已调研但用户决定暂不做（2026-06-16，有 M3D 即可），结论已存档备恢复。** 下一步重点：纯视觉 UI 人工验收（浏览器 MCP 不可用）、M3D 中文输出优化（已观测中文 prompt 质量差）、服务常驻守护。
- **3D 影像输入接口待办**：
  - [x] 第一层 volume 真实上传 + 预处理 + 展示：`volume3d.py` + `/volume/*` 接口 + `Picker3D` 上传按钮（.nii/.nii.gz/.npy），前后端端到端打通 ✅ 2026-06-05
  - [x] M3D-LaMed-Phi-3-4B 权重下载 + 完整性校验：`models/M3D-LaMed-Phi-3-4B/` 4 分片 16.19GB（=index 声明 16.2GB），header 可读、配套小文件齐 ✅ 2026-06-05
  - [x] **M3D adapter MVP**：venv m3d 依赖安装 + `m3d_selftest.py` 随机/真实 volume 自测 + `m3d_service.py` 独立服务 + `/chat volume_vids` 路由 + `App.jsx handleSend` 注入 vid，后端 SSE/DB 落库打通 ✅ 2026-06-09
  - [x] 固化 M3D 服务部署：`start_m3d_stack.sh`（幂等+健康检查+选卡+tmux med-3d+日志），一键起 M3D(8200)+轻量后端(8000) ✅ 2026-06-12
  - [x] Picker3D 历史上传复用：拉 `/volume/list` 并入网格，刷新后上传过的 volume 可再次选用 ✅ 2026-06-12
  - [x] 前端通路验收（经 5177 vite proxy `/api`）：volume/list、gallery/datasets、/chat 完整字段+volume_vids SSE、/history 回放 全过 ✅ 2026-06-12
  - [ ] **纯视觉 UI 人工验收**（浏览器 MCP 不可用，需人工）：5177 打开 → 选历史 volume/上传 → 顶部幻灯片渲染 → 提问 → 聊天气泡显示 M3D 回答
  - [ ] **M3D 输出质量与语言优化（已观测到问题）**：中文 prompt 输出零散且偏英文，英文 prompt 才完整；需 prompt 语言包装 / 后接中文模型翻译总结 / 单多 volume 模板
  - [ ] M3D 服务常驻守护（开机/掉线自拉起），当前仅手动跑 `start_m3d_stack.sh`
  - [~] **Photon 路线（第二条）—— 已调研，用户决定暂不做（2026-06-16，有 M3D 即可），搁置**。调研结论（恢复时直接用）：
    - 框架：Photon = **ms-swift 定制 fork**（源码已拉到 `/local_data/medical/models/Photon/`，含 `swift/photon`），推理走 `swift infer --model <ckpt> --infer_backend pt --model_type qwen2_5_vl --template photon_s1 --stage S1`，**非** `transformers.from_pretrained`
    - 权重：Photon-S1（通用，≈7.5GB，Qwen2.5-VL-3B 底座，`pytorch_model-0000{1,2}-of-00002.bin`）/ S2（任务微调）；通用推理用 S1。HF: `Alibaba-DAMO-Academy/Photon-S1`，**未下载**
    - 依赖（与 M3D 冲突，须独立 venv）：`torch 2.7.0+cu126`、`transformers==4.51.3`、`trl==0.18.2`、`flash-attn`、`ms-swift[all]`（`pip install -e .` 装定制 swift）、`simpleitk==2.5.0`、`monai==1.4.0`、`numpy==1.26.4`
    - 预处理：CT `.nii.gz` → RAI 重定向 → resample (1,1,1)mm → center crop/pad (364,364,364) → HU clip [-1000,1000]；数据用 ms-swift 的 `videos` 字段（`<video>` 占位）
    - 落地步骤（恢复时）：建 venv photon → 下 S1 → 写 `build_photon_input` → 改造单卡单样本 `swift infer` → `photon_service.py` + `/chat` 按模型分发 → 前端模型选择
  - [ ] DICOM 上传（先 .zip）后置
- **独立画廊待办**：
  - [ ] 浏览器实际验收 `?view=gallery3d`：卡片滚轮横滑、悬停切片播放、单击放大逐层、M3D 报告文本
  - [ ] 3DRad 原始 `.npy` 体数据后端转图后纳入（较复杂，后置）
- **当前部署**（2026-06-15 GPU 池 + LRU 架构）：
  - **GPU 池 = GPU 4,5**（`VLLM_GPUS=4,5`）：每模型默认占 1 卡，受管模型动态端口从 8140 起；池有空卡就并存、池满按 LRU 淘汰最久未用模型腾卡。所有本机模型均为受管（远程 397B 仍外部）。
  - 切换模型：选未加载的 → 用空卡起新实例（不顶替已加载的）；池满才淘汰 LRU；切回仍在显存的模型秒回（实测 0.025s）。
  - GPU 6 → embedding `qwen3-vl-embedding`（端口 65507，tmux `rag-emb:emb`）→ `/rag/status embedding_service_ok=true`，**不在池内**
  - GPU 7 → M3D-LaMed（端口 8200），后端 `M3D_SERVICE_URL` 指向它，**不在池内**，3D 路由可用
  - 后端 `serve_vllm.py`（端口 8000，tmux `med-3d:backend`；当前常以 `DEMO_SKIP_MODEL_STARTUP=1` 起，因本机 GPU 满；`M3D_SERVICE_URL=http://127.0.0.1:8200`）
  - **远程外挂**：`10.31.112.47:8000` → `Qwen3.5-122B-A10B-stage3-16k-ckpt212`（前端展示 `122B-stage3-ckpt212`），不占本机 GPU 池
  - 前端：5173 稳定版 / 5177 RAG 实验入口均可在模型下拉里选该远程模型
  - `/vllm/status` 新增 `pool_gpus` + `loaded_models`（含每模型 gpus/port/ready/last_used）；想并行更多模型把 `VLLM_GPUS` 配更多卡；`Lingshu-32B` 占 2 池卡
  - **待办**：
    - [ ] 浏览器人工验收：5173/5177 选 `122B-stage3-ckpt212` 做文本/多图问答
    - [ ] 【表格电子化】显卡空闲后起多模态模型，端到端联调 `/table/ocr`，用真实医疗表格评估识别质量（单元格/结构准确率）
    - [ ] 【表格电子化】据实验决定是否引入专用表格 OCR（如 PaddleOCR PP-Structure）+ 当前 LLM 做后处理校正
    - [x] 【RAG 多语料库】`rag_corpus` 注册表化（`RAG_CORPUS_REGISTRY`）+ `GET /rag/corpora` + 前端 RAG 区语料库下拉（war_trauma 就绪 / general_med 占位）✅ 2026-06-02
    - [ ] 浏览器侧人工验收 5177 入口的「深度搜索」流程：上传纯文本问题、切到深度搜索 Tab、看检索来源面板是否正常展示 3 段教材片段、回答是否回指
  - [ ] 5173 验收：任务 Tab 只剩 3 个、`【XXX】` 卡片标题视觉效果、模型默认走证据化卡片 SP
  - [ ] 评估是否要为「药盒识别」任务接入小一些的 OCR 流水线或 prompt 模板 v2（当前仅靠 SP 引导）
  - [ ] 评估是否把 `task_mode` 也加入 `/sessions` 聚合，让历史侧栏直接显示首条任务标签
  - [ ] 深度搜索回答中的 `[i]` 引用自动链接到「检索来源」面板对应卡片
  - [ ] vllm `adopt_existing` 在 backend 启动时 health-check 失败导致 vLLM 被重启，建议把 adopt 重试窗口或 timeout 调大
  - [ ] 验证 5177 RAG 实验入口的纯文本、单图、多图问答链路（沿用上轮 todo）
  - [ ] 根据检索来源展示效果优化 RAG UI 和证据摘要长度（沿用上轮 todo）
  - [ ] 添加基础 API Key 认证中间件（P0）
  - [ ] 拆分 `App.jsx` 为模块化前端组件（P0）
  - [ ] 异步化 DB 和 HTTP 调用，解决事件循环阻塞（P1）
  - [ ] 解决 `session_context` 内存与 DB 状态不一致问题（P1）
  - [ ] 图片存储从 base64-in-DB 迁移到文件系统（P1）
  - [ ] 添加请求频率限制和文件大小限制（P1）
  - [ ] 把 embedding 服务（GPU 7 / 65507）写进 `deploy_demo.sh` 或独立脚本，避免手动 tmux 启动（P1）
- **中长期计划**：
  - 容器化部署（Dockerfile + docker-compose）
  - 前端迁移 TypeScript
  - CI/CD 流水线
  - 结构化日志 + 监控指标
  - 多用户隔离与权限体系
- **最后更新**：2026-07-26（Dialogue 多源附件输入 Phase 1）

---

## 每日记录

### 2026-07-26

**完成事项**：
- [x] 从 `develop` 当前工作树创建 `feat/dialogue-multisource-input`（保留原有未提交 README/模型收敛/离线部署文档改动）。
- [x] 对比 med-mas 与 Dialogue 输入管线，确定采用“选定解析器复制适配进 Dialogue”的独立运行方案，不通过 med-mas HTTP 代理。
- [x] 新增 Dialogue ingestion 包、附件 API、受控预览、manifest/摘要注入、`attachments_json` 历史快照。
- [x] 前端新增“多源资料”多文件/文件夹上传、状态托盘、安全预览和消息附件展示。
- [x] 修正预览契约（公开 `preview_kind`，文本/扫描 PDF 与 DICOM 首帧可预览）及 ECG/WFDB 扩展兼容；文件夹上传自动跳过不支持文件。
- [x] 验证：新增组件 eslint clean；`npm run build` 通过；部署环境 py_compile、附件功能冒烟与 FastAPI API 冒烟通过。
- [x] 启动 Dialogue 前后端（5140/8010）；经前端 `/api/dialogue` 代理上传并解析 Markdown 成功，状态 `ready`，受控预览返回正确文本。
- [x] 多源资料增加复制粘贴、文件/文件夹拖拽；目录递归保留相对路径，纯图片仍走原视觉输入。
- [x] DICOM 全文件解析并接入模型视觉输入：多帧均匀抽帧（默认8帧/文件、64张/聊天，可配置），所有摘要进入上下文；截断计数与索引显式提示。
- [x] 重启 5140/8010；经前端代理上传 6 帧合成 CT DICOM，`ready`、`model_image_count=6`，选中索引完整。
- [x] 修复消息气泡 DICOM “暂无预览”：附件快照保留 preview 字段，旧历史字段缺失时按 batch manifest 自动补齐；运行中 preview API 返回 `200 image/png`。
- [x] 新增统一“系统配置”抽屉：模型、推理参数、多源/DICOM预算、各任务System Prompt集中管理；DICOM预算通过 `/runtime-config` 运行时保存，无需重启。
- [x] 重启 5140/8010 并验证运行时配置：默认8/64→更新12/80生效；越界返回400；验证后恢复默认8/64。
- [x] 精简聊天输入区：移除 Think/System Prompt/编辑/模型选择/推理参数/独立多源与3D按钮；单一“+”统一图片、多源文件、资料文件夹、实验版3D输入；系统配置入口移至左侧栏。
- [x] 聊天栏恢复紧凑模型下拉，并改为直接使用 `/models`（模型 API 配置注册表）作为唯一数据源；CRUD后自动新增/更新/移除，不再维护localStorage白名单。
- [x] 多源提示明确支持：图片、DICOM、PDF、CDA/XML、JSON、文本/Markdown、ECG/WFDB，可选择/粘贴/拖入。
- [x] 系统设置新增外部模型 API 管理：模型CRUD、API Base/Model ID/API Key、Think与推荐参数、连接测试、内置覆盖/恢复；配置持久化0600且密钥不回显。
- [x] 重启5140/8010并在线验证模型配置：新增→`/models`可见→连接测试命中→修改→删除全部成功；9项unittest通过。
- [x] 模型配置移除用户可见“名称”：服务端自动生成隐藏internal_id；显示名全局唯一；聊天栏只显示display_name、请求仍用internal_id。13项unittest与在线重复校验通过。
- [x] 统一聊天瀑布流用户输入与模型回复背景透明度（共同使用 `var(--surface-card)`）。
- [x] 用户头像增加品牌浅色圆形底、边框和轻阴影，改善各主题可见性。

**发现/结论**：
- 当前实现适合作为 Dialogue Phase 1 附件上下文层；不要把 med-mas LangGraph/Agent 状态整体复制进聊天。
- WSI、超声视频、扫描 PDF OCR 等重型能力需要独立派生资产任务和清理策略，后置更稳妥。
- 当前部署环境未安装 pytest；实现代理曾跑通 11 项测试，父级新增用例需在有 pytest 的开发环境补跑。

**下一步**：
- 浏览器实测选择/粘贴/拖入真实病例文件夹，检查文本、图片、DICOM/PDF预览及模型回答。
- 增加附件所有权、删除/过期清理和认证。
- 为 `/model-configs*`、`/runtime-config`、`/system-prompt` 增加管理员鉴权。
- 评估 Phase 2：WSI、超声 cine、PDF OCR、标准 12 导联 ECG。

### 2026-07-14

**完成事项**：
- [x] 前端可查看病例原始数据：CDA 全文 + DICOM 影像（缩略图/大图/多帧滑块）。装 pydicom（Med_display，已记环境台账）；后端 `source-view`/`dicom-frame`；X光/超声渲染正确（修超声偏绿）。
- [x] 多源诊疗工作台对齐真实病例目录 4 类 + 文件夹上传（webkitdirectory）+ 后端 CDA/DICOM 解析（`/diagnosis/cases`、`/diagnosis/sample-case`、`/diagnosis/parse-sources`）+「加载服务器真实病例」。联调：真实病例 14 资料正确归 4 类、生成 9 小节方案 10.2s。
- [x] 新增「多源输入辅助诊疗智能体系统」三栏工作台（`DiagnosisWorkspace.jsx` + `diagnosisSampleData.js`）+ 后端 `/diagnosis/generate-plan`；侧栏入口「多源辅助诊疗工作台」+ `?view=diagnosis`。
- [x] 联调：低钠（无 RAG）与战创伤（带 RAG，命中 3 条真实证据）均生成 9 小节结构化方案。
- [x] 恢复：tmux server 曾整体崩溃（非本次 Ctrl-C 所致，影响全机 tmux session），重建 `med-3d:backend`(8000) 与 `rag-emb:emb`(65507/GPU6)，`embedding_service_ok=true`。
- [x] 修复多图「复用输入」：支持 blob:/data: URL，写入 originFileObj+thumbUrl。
- [x] 修复 Think 思维链：兼容远端 content 内「思考...</think>答案」无开标签；流式中按 enable_think 展示思考块。

**下一步**：
- 浏览器验收多源工作台：加载样例→查看分源摘要→生成方案→看 RAG 证据/风险高亮/导出。
- 浏览器验收：2 张图「复用输入」回到预览；开 Think 出现可折叠「思考过程」。
- 视需要：DICOM 真解析、上传文件深度解析、方案 [1][2] 回指、病例落库。

### 2026-07-13

**完成事项**：
- [x] 前端默认 Max Tokens 改为 128K（131072），选模型不再被 recommended 覆盖。
- [x] 任务模式不同默认 prompt 同步到边栏 System Prompt（按任务展示合成文本 / 可保存覆盖）。

**下一步**：
- 浏览器刷新验收：推理参数 Max Tokens=131072；切换健康问答↔战创伤诊断后点「编辑」可见不同任务段。

### 2026-07-12

**完成事项**：
- [x] 探测 `10.31.112.47:8000` 当前模型为 `Qwen3.5-122B-A10B-stage3-16k-ckpt212`，并注册为远程外挂端点。
- [x] 前端展示名 `122B-stage3-ckpt212`；5173/5177 `/api/models` 可见；`/chat` 端到端流式问答通过。
- [x] 本机 GPU 满载下以 `DEMO_SKIP_MODEL_STARTUP=1` 重启 8000（tmux `med-3d:backend`）。
- [x] 默认模型改为远程 122B；确认启动慢因是本机模型 GPU 预加载（~100s），远程 preload ~10ms。
- [x] 修复 RAG failed：embedding 服务 65507 自 06-20 宕机；在 GPU6 重拉起 `qwen3-vl-embedding`（util 0.3 / max_model_len 8192）；`/rag/status embedding_service_ok=true`，122B+RAG 端到端通过。

**下一步**：
- 浏览器刷新验收默认已是 `122B-stage3-ckpt212`、RAG 开关可检索。
- 若远端换模型，改 `VLLM_122B_MODEL_ID` 或更新 `MODELS` 条目。

### 2026-07-06

**完成事项**：
- [x] 战创伤演示新增「模型对比」视图（本方 vs GPT-5.5 双栏并行流式 + Rubric v3 六维度评分对比 + 共同输入卡）。
- [x] 一页综合说明幻灯片 `docs/war_trauma_overview.html`（16:9，本地导出 PPT）。
- [x] 系统命名建议：**战创智链 / TraumaChain**（待用户确认后统一到页头/PPT/文档）。
- [x] 汇总战创伤模块状态 → `docs/README_战创伤综合救治系统.md`（专项 README）。

**下一步**：
- 命名确认后统一改页头标题（WarTraumaDemo `S.title`）、PPT 首页、README 标题。
- 视需要接真实 GPT-5.5 API 做实时对比。

### 2026-07-05

**完成事项**：
- [x] 了解 `战创伤评测体系总览.md`（chenchi 目录）：三套评测（独立分类/场景化单轮 rubric v3/串联）+ 关键点 prompt-lite（题面不泄露 MARCH/START，与"prompt 里写框架"要区分：仅训练GT/演示可用）。给出前端评测展示建议（三层下钻 + 串联复用瀑布流）。
- [x] 【5173 稳定版精简】新增 `VITE_STABLE_DEMO` flag：稳定版输入框只留「健康问答/战创伤诊断」，隐去报告解读/药盒识别/深度搜索/表格电子化 + 3D影像画廊；新增 `war_trauma_diag` 任务（前端 fallback + 后端 TASK_MODE_PROMPTS/META），按 task_mode 追加不同 system prompt。`package.json` dev=稳定版、dev:full=完整、dev:rag(5177)=实验版全功能。build/py_compile 通过。**待重启 5173 + 8000 生效**。

- [x] 已重启 5173（稳定版，游离进程重起）+ 8000（tmux med-3d:backend，`DEMO_DEFAULT_MODEL=0516-13000`，`VLLM_GPUS=4,5`）。默认模型 0516-13000（前端 preferredDefault + 后端 /models 一致），`/task-modes` 含战创伤诊断，`vllm_ready=True`。5177/RAG-embedding 未受影响。

- [x] 战创伤综合救治一页 HTML slide（`docs/war_trauma_overview.html`，本地打开导出 PPT）。
- [x] 战创伤演示新增「模型对比」视图：本方 vs GPT-5.5 双栏并行流式（`MODEL_COMPARE` + `ModelCompare` 组件），完成后 Rubric v3 六维度评分对比（本方90 vs GPT63，领先+27）。GPT 侧为代表性对照（非实时API）。

**下一步**：
- 人工验收 5173：只剩「健康问答/战创伤诊断」两任务、无 3D 画廊入口、默认选中 0516-13000、切到战创伤诊断走专用 SP。
- 人工验收 `?view=war-trauma` →「模型对比」→「开始并行对比」的双栏流式与评分。
- 如需真实 GPT-5.5 API 实时对比：接入 key + 后端路由（当前为代表性对照）。
- 评测展示若要落地：定位 huojianfan 下 rubric_v3/chained_100 实际产物，用 canvas 做评测 dashboard 原型。

### 2026-07-03

**完成事项**：
- [x] 【二段自动化重排】脚本 `docs/wse_sec2_reorg.py`：按检查框架把「二、阶段流程处置」各分项归整到「1. 按X方式进行处理」+ (a)(b)(c)… 子项。通用识别 MARCH(540)/ABCDE(458)/START(540)，其它(394)原样；框架名/字母/中文从原文提取。修正了 ABCDE 误判为 MARCH、START 正文含"START"误并入两个坑。全量 1932 无损转换（其它段改动0/二段正文丢失0），输出 `/tmp/train_sft_sec2_reorg.jsonl`（最终位置待定）。
- [x] 【prompt/输出 v2 规范】据用户三点要求产出 `docs/war_trauma_prompt_v2.md`：阶段→检查框架(MARCH/START/ABCDE/围手术期/洗消)映射、阶段→结构化摘要字段(按阶段适配)、全 user 的 prompt 模板+各阶段实例、assistant 六段目标格式(五段自然语言+结构化摘要JSON，含MARCH/START示例)。生成器脚本 `/tmp/wse_build_v2.py` 真实样本验证通过。**判断**：去自评+摘要通用字段可规则升级；框架化+完整摘要须用新prompt重生成(纯规则relabel会致标题内容不符)。
- [x] 【system prompt 提炼】`docs/war_trauma_system_prompt.md`（后因训练不支持 system 改为 user 版 v2，已加注指向）。
- [x] 接入真实训练数据 `wound_stage_eval_train_sft_promptlite_ct4`（1932 SFT + 1388 创面图）。分析确认：单张创面图 + 阶段（伤员发生地/野战分类场/重伤救治组/手术组…）+ 固定五段输出（图像判读/阶段流程处置MARCH/伤情特异处置/分类伤标后送去向/安全禁忌）；伤标红绿黄；**同一伤员跨阶段**（wse_0000）。
- [x] 抽取脚本 `/tmp/wse_extract.py` → `g9v_med/src/warTraumaMockData.js`（wse_0000 三阶段真实样本 + 手术组真实样本）+ 3 张真实创面图入 `public/war_trauma/`。
- [x] 前端真实数据驱动（`WarTraumaDemo.jsx`）：主模态改「创面照片」单模态；新增五段解析/伤标/去向；`runMockFlow` 回放真实五段；立即处置=二阶段流程处置、状态条=真实伤标+后送去向、评估分析=完整真实五段；场景显示真实任务要求、载入各阶段真实伤情。删旧手写 mock/解析。`eslint`/`build` 通过。

**下一步**：
- 纯视觉人工验收 5177 `?view=war-trauma`：真实创面图渲染、五段输出、伤标/去向、同一伤员 wse_0000 阶段流转。
- 视需要把这批（分析过程视图 + 业务流程阶梯条 + 多场景流转 + 真实数据驱动）一并 commit。
- 后端 `/war-trauma/analyze` prompt/输出对齐真实五段，做真机（非 mock）联调；如需更多样本重跑抽取脚本。

### 2026-07-01

**完成事项**：
- [x] commit 战创伤演示两版：`f28043a`（版式重构 + 亮色主题）、`828e4b6`（分析过程视图 + 评估分析 markdown + 交互优化）。
- [x] 前端交互演进（`WarTraumaDemo.jsx`，工作区）：新增「分析过程 / 决策视图」切换（默认分析过程）；多模态分析过程时间线（输入→逐模态感知带缩略图+扫描动画+流式→融合，结束后整体折叠为结论摘要）；融合以下直接暴露状态条/立即处置/评估分析；「结构化评估」改「评估分析」以 markdown 流式输出；演示模式内置 SVG 示例缩略图。
- [x] 接入《战伤救治规则(2024)》：`docs/资料.docx` 已存；用 Python 标准库提取为 `docs/资料.txt`；梳理业务流程写入 `docs/战伤救治业务流程.md`（分级救治四级阶梯 + 检伤/分类/救治/后送作业循环 + 场景映射 + AI 结合点）。
- [x] 演示系统展示业务流程结合：顶部新增「战伤救治规则(2024)·分级救治流程」阶梯条（Ⅰ→Ⅱ→Ⅲ→Ⅳ + 时效/范围/机构），按所选场景高亮当前救治级别，场景选择标注阶梯级别，一行点明「AI 辅助贯穿：检伤→分类→处置→后送」。`eslint` clean、`npm run build` 通过。

- [x] 瀑布流（初版一例一例）→ 修正为**同一伤员多场景流转**：`rounds` 存该伤员已流转场景（scene/level）+ `handleNextScene`（沿阶梯进入下一场景、继承描述）+ `handleNewCase`（换新伤员）；阶梯条体现流转进度（✓已处置/当前/未到）；按钮「进入下一场景：<下一场景>」。`eslint`/`build` 通过。

**下一步**：
- 纯视觉人工验收 5177 `?view=war-trauma`（IDE 内置浏览器访问不到本机端口）：阶梯条流转进度、场景推进、历史场景归档折叠、评估分析 markdown。
- 视需要将「分析过程视图 + 业务流程阶梯条 + 多场景流转瀑布流」这批工作区改动一并 commit。
- 视需要按救治阶梯差异化 MOCK 内容（当前各场景分析相同）；确认立即处置大卡与评估分析处置内容是否去重。

### 2026-06-29

**完成事项**：
- [x] 确认 5177 RAG 前端已由 Vite 进程监听，`http://127.0.0.1:5177/` 返回 200，可继续用于前端人工验收。
- [x] 新建分支 `feature/war-trauma-assist-demo`，按设计稿升级**战创伤辅助演示系统**：
  - 后端 `serve_vllm.py` 新增 `POST /war-trauma/analyze`（SSE 编排：逐模态感知分析 → 结构化 6 卡片处置建议）+ 战创伤常量 + `_extract_conclusion()`。
  - 前端新增 `WarTraumaDemo.jsx`（深蓝仪表盘整页：场景/描述/三模态上传/模型分析/流式分析折叠留结论/卡片化处置建议），`App.jsx` 接 `?view=war-trauma` 深链 + 侧栏入口。
  - `py_compile` + `npm run build` 通过；隔离测试后端（8001/GPU7/9B-burn-continue）端到端联调通过：SSE 事件序列、结论抽取、6 小节卡片均正确；测试后端已关、GPU7 已释放、线上 8000 未受影响。

**下一步**：
- 重启线上 8000 加载新端点（需空 GPU；GPU4 当前近满），在 5177 侧栏「战创伤辅助演示」做纯视觉人工验收。
- 视需要微调提示词/卡片样式，决定是否把演示结果落库为历史。
- 继续按需人工验收 5177 的深度搜索 / 3D 影像入口交互。

### 2026-06-16

**完成事项**：
- [x] 存储清理与模型迁移：删除 `grpo_train/output` 下 3 个 GRPO 重 checkpoint（仅保留外层小日志/图片，`output` 从约 356G 降至约 45M）；将 `/local_data/medical/models` 下实际模型权重迁移到 `/ultrafast_share/yanchangdong/models/medical/models/` 并在原路径回填软链接。
- [x] 调研 Photon 第二条路线：拉官方源码到 `/local_data/medical/models/Photon/`，摸清框架(ms-swift fork)、权重(S1≈7.5GB/S2)、依赖(torch2.7+cu126/transformers4.51.3/flash-attn/ms-swift/simpleitk/monai)、调用(`swift infer --template photon_s1`)、预处理(RAI/1mm/364³/HU clip)
- [x] 核查现状：M3D 三服务(8000/5177/8200)仍在跑，M3D 模型常驻 GPU7 约 15.5GB

**决策**：
- 用户决定**暂不做 Photon**（有 M3D 即可）。调研结论已存档到「3D 影像输入接口待办」区，将来恢复可直接照做。Photon 源码(4.7M)保留，临时 tarball 已删。
- GRPO 三个 checkpoint 均为 2026-03-30 产物，未发现训练恢复进程引用；本次删除 checkpoint 权重和 optimizer state，保留 `runs/images` 等轻量实验痕迹。

**发现/结论**：
- GPU 当前紧张：0-3 满(77G,外部训练)、4-6 占用(含 6/15 起的 9B-burn vLLM 在 4/5、embedding 在 6)、7 被 M3D 占 16.6G；这也是暂缓 Photon(需大显存跑 364³)的现实因素之一。
- G9 相关本地大模型权重已由 `/local_data` 迁到 ultrafast，原路径软链接保持兼容；迁移总记录见 `/ultrafast_share/yanchangdong/models/README.md`。

**下一步**（聚焦 M3D 收尾）：
- 纯视觉 UI 人工验收 5177、M3D 中文输出优化、M3D 服务常驻守护

### 2026-06-15

**完成事项**：
- [x] 在 demo 注册新模型 `9B-burn-continue`（path `/ultrafast_share/home/vie/xr_0610_ckpt/burn`，共享存储 node12 可直达）：`serve_vllm.py` 的 `VLLM_MODEL_SPECS` + `MODELS` 各加一项（默认 spec，受管 8100），`App.jsx` fallback 列表同步追加
- [x] 确认架构兼容：burn 的 config 与 `0516-13000` 逐字一致（qwen3_5 / linear_attention / tf 4.57.0.dev0），现有 vLLM 0.17.2 + transformers 5.3.0 可服务
- [x] 重启 8000 后端（skip-startup + `VLLM_GPUS=4,5` + 保留 `M3D_SERVICE_URL=8200`）→ `/models` 含新模型；`/models/load` 后台加载，GPU4/5 TP=2 就绪
- [x] 启动 embedding 服务（GPU6/65507，tmux `rag-emb`）→ `/rag/status embedding_service_ok=true`
- [x] 端到端验收：新模型非 RAG 生成正确中文；经 5177 `/api/chat` 用新模型 + `enable_rag=true&deep_search` 命中战创伤教材（score 0.85）并流式生成；M3D 3D 路由 `/volume/list` 200 仍可用

**发现/结论**：
- startup 钩子是同步阻塞且预载时 `adopt_existing` 会空等最多 120s，故用 `DEMO_SKIP_MODEL_STARTUP=1` 秒起后端 + `/models/load` 后台加载，避免长时间阻塞
- 新模型与现有受管模型共用单个 8100 vLLM 实例，UI 切到别的模型会顶替它

**下一步**：
- 纯视觉人工验收 5177：选 `9B-burn-continue` + 勾选 RAG 提问，看「检索来源」面板与回答
- 如需 `9B-burn-continue` 与其它模型并行常驻，可仿 8102 给它配独立端口
- 待评估该 checkpoint 的真实医学质量（本次仅验证工程链路）

**追加（同日，新增 Burn-4B）**：
- [x] 注册 `Burn-4B`（4B 同族）：发现源目录被拆开（顶层只有 config/index、权重在 `checkpoint-104/`），用软链接组装可加载目录 `/local_data/medical/models/Burn-4B`（不动 vie 原目录），`serve_vllm.py` SPECS+MODELS + `App.jsx` fallback 各加一项
- [x] adopt 重启保活：`kill -9` 旧后端使 8100 孤儿存活 → `DEMO_DEFAULT_MODEL=9B-burn-continue` 重启 adopt 成功，9B 全程不卸载；`/models` 含 Burn-4B、5177 代理可见、M3D 路由仍 200
- [x] Burn-4B 运行时实测：改为独立端口 8103（GPU7，TP=1）与 9B 并行；组装目录加载成功、非RAG+RAG 对话均正常生成（详见 changelog）
- [ ] 若 vie 完成下载把权重合并回顶层 `burn-4B/`，可把注册路径改回顶层并删组装软链
- [x] （已被下一条池化重构取代）专用 Burn-4B(8103) 手动进程 —— 现 Burn-4B 也走 GPU 池统一管理

**追加（同日，vLLM 管理重构为 GPU 池 + LRU）**：
- [x] 把 `VLLMManager` 从「单槽位固定端口 8100」重写为「GPU 池 + LRU 多实例」：池=`VLLM_GPUS`(默认 4,5)，每模型默认 1 卡、独立端口(8140起)、独立进程；池有空卡并存、池满 LRU 淘汰最久未用
- [x] 本机模型统一受管（0410 入 specs，去掉 49000/Burn-4B 独立端口；远程 397B 仍外部）；`VLLMModelSpec` 默认 TP=1，Lingshu 保留 TP=2(占 2 池卡)
- [x] 路由/端点全部走池：`ensure`/`/models/load`(秒回已加载)/`/models/unload`(单个或全部)/`/vllm/status`(+pool_gpus/loaded_models)/startup(非阻塞后台加载)/translate/rerun 用动态 api_base
- [x] 端到端验证：9B→GPU4、Burn-4B→GPU5 并存；第3个模型(Qwen3.5-9B)触发 LRU 淘汰 9B；切回 Burn-4B 0.025s 秒回；池内对话经动态端口正常生成
- [ ] 前端可考虑展示 `loaded_models`（哪些模型在显存里、各占哪张卡），让用户知道切哪个会秒回
- [ ] LRU 淘汰会中断被淘汰模型的在途请求；如需"保护正在生成的模型不被淘汰"可加最小保护窗口
- [ ] 受管 vLLM 实例由后端进程托管，后端重启会全部停掉重来；如需常驻可另设计

### 2026-06-12

**完成事项**：
- [x] 新增 `start_m3d_stack.sh`：一键幂等启动 M3D 服务(8200, GPU7) + 轻量后端(8000, 零显卡)，含健康检查/tmux/日志，固化 M3D 服务部署
- [x] `Picker3D` 拉 `/volume/list` 复用历史上传 volume（刷新后可再次选用）；修复 `withLabel` 覆盖 '本地上传' 标签的小问题
- [x] 恢复服务并端到端验收：经 5177 前端真实通路（vite proxy `/api`）验证 volume/list、gallery/datasets、/chat 完整字段+volume_vids SSE、/history 回放全过；M3D 模型常驻 GPU7 约 15.5GB

**发现/结论**：
- 浏览器 MCP（cursor-ide-browser）当前不可用（available tools 为空），纯视觉 UI 自动验收做不了；已用前端真实网络通路+完整字段充分验证后端，视觉渲染需人工点一下
- 中文 prompt 时 M3D 输出零散且偏英文，英文 prompt 才完整 → 中文 prompt 包装/翻译是必须优化项

**下一步**：
- 人工在 5177 走一遍：选历史 volume/上传 → 顶部幻灯片 → 提问 → 看 M3D 回答气泡
- 做 M3D 中文输出优化（prompt 语言包装或后接中文模型）
- 视需要把 M3D 服务做成常驻守护；之后接 Photon

### 2026-06-09

**完成事项**：
- [x] 继续 M3D 接入：在 venv `/local_data/medical/envs/m3d` 安装并锁定依赖（`torch 2.3.1+cu121`、`transformers 4.42.4`、`monai 1.3.0`、`numpy 1.26.4` 等），避免污染主后端 `Med_display`
- [x] 跑通 M3D 加载/推理自测：随机体数据与真实上传 volume `5bc866c50d3d4e38` 均输出 `SELFTEST_OK`
- [x] 新增 `m3d_service.py` 独立推理服务（8200）：`/health`、`/m3d/infer` 可用，GPU 0 常驻加载 M3D-LaMed-Phi-3-4B
- [x] `serve_vllm.py` `/chat` 新增 `volume_vids` 路由：带 3D volume 时绕过 vLLM，转发 M3D 服务，以 SSE 返回并落库
- [x] `App.jsx` `handleSend` 注入 `volume_vids`，允许只选择 3D volume 即发送
- [x] 验证：`py_compile` 通过、`App.jsx` 无新增 lint、`npm run build` 通过、`/chat volume_vids` 端到端返回并 DB 落库

**发现/结论**：
- M3D 依赖解析要锁版本：最新 `monai/accelerate` 会诱导 pip 升级 torch 到 2.12，需显式固定 torch 并用 `--no-deps` 安装 `transformers/monai/accelerate`
- Tokenizer 初始化需要 `protobuf`；补装后正常
- 当前 M3D 输出偏英文，工程链路已通但医学质量未评估，不能把测试输出当作诊断能力结论

**下一步**：
- 浏览器验收 5177 的真实上传/选择 volume → 聊天提问链路
- 写 M3D 服务启动脚本或纳入部署流程，避免手动启动 8200
- 优化中文输出、多 volume 模板与异常提示，再考虑 Photon adapter

### 2026-06-05

**完成事项**：
- [x] 第一层 volume 真实上传管线前后端端到端打通（`volume3d.py` 模型无关层 + `serve_vllm.py` 4 个 `/volume/*` 接口 + `Picker3D` 上传按钮 + 统一 `sliceUrl` + `SliceViewer` 兼容上传 volume）；自测 + `npm run build` + nifti 上传实测全过
- [x] M3D-LaMed-Phi-3-4B 权重下载收尾（`dl_m3d.sh` curl 续传走 Clash 日本 IEPL 节点）：4 分片 16.19GB 与 index 一致、safetensors header 逐个校验通过、mm_projector/tokenizer/config/modeling 等配套齐全

**当前状态快照**：
- 权重：`/local_data/medical/models/M3D-LaMed-Phi-3-4B/`（safetensors 套，已排除 16GB fp32 `model.bin`）
- 环境：`Med_display`(conda，有 numpy/nibabel/scipy/torch/transformers，缺 SimpleITK/pydicom/monai)；备用 venv `/local_data/medical/envs/m3d`(py3.10，空壳待装依赖)
- 服务：后端 8000（`DEMO_SKIP_MODEL_STARTUP=1`，零显卡）、前端 5177（dev:rag）均在跑
- 前端 `batch3d`（上传/选中的 volume 批次）已可展示，但**尚未注入对话**

**下一步（M3D adapter，权重已就绪可直接做）**：
1. 加载自测：`Med_display` 试 `AutoModelForCausalLM.from_pretrained(..., trust_remote_code=True)`，观察是否因 transformers 版本 / monai 缺失报错
2. 若 Med_display 不兼容：在 venv `envs/m3d` 装 M3D 官方 requirements（transformers 指定版本 + monai 等）再试，全程不动 Med_display
3. 跑通 VQA/报告生成单测（`build_m3d_input` → `<im_patch>` → `generate`）
4. 封装推理进程 + `serve_vllm.py` 路由 + `handleSend` 注入 `batch3d`
5. M3D 跑通后按同套流程接 Photon（依赖更重：SimpleITK/monai/364³ 预处理）

### 2026-06-04

**完成事项（晚些追加）**：
- [x] 与用户对齐 5 个 3D 数据集结构（volume=一摞切片；同体内切片空间连续，不同 volume 如 amos_0008/amos_0013 仅同数据集、无空间/时间关系）
- [x] 把对话内 3D 输入接口改为「体↔切片」双层：抽出 `Coverflow`，新增 `VolumeCube`(立方体堆叠)/`SliceFrame`(单层)，`Slideshow3D` 单 volume 直进切片层、多 volume 立方体幻灯片可钻取返回；`SliceViewer` 支持 `startIndex`；`App.jsx` 改 `onOpenSlice` 钻取定位层
- [x] 验证：新文件 eslint clean、`npm run build` 通过、5177 HMR 热更新
- [x] 修复选择器框选取消：从已选卡片开始拖框进入 remove 模式，红色预览并批量取消框内项；从空白/未选项拖框仍批量加入
- [x] 调研 M3D / Photon：确认 M3D 输入 `.npy 1*32*256*256`、Photon 输入 `.nii.gz` 且需 RAI/1mm spacing/364³/HU clip；本地暂无权重，Med_display 有 nibabel 但缺 SimpleITK/pydicom/monai

**完成事项（早些）**：
- [x] 新增 3D 影像展示画廊：`gallery3d.py`（数据集注册表 + 切片自然排序 + axial 子目录 + 路径逃逸/越界校验）、`serve_vllm.py` 4 个 `/gallery/*` 接口、`Gallery3D.jsx`（横向卡片轮播 + 滚轮转横滑 + 悬停 cine + 切片浏览器）、`App.jsx` 接线（`?view=gallery3d` 深链 + 侧栏入口）
- [x] 探明 5 个 3D 数据集形态：均为「病例=一叠切片图」；3DRad/AMOS 切片在病例目录、M3D 在 `Axial_*` 子目录且文件名非零填充需自然排序
- [x] 验证：`py_compile` 通过、`gallery3d` 自测全绿、`npm run build` 通过；起测试后端端到端实测 4 接口（4 数据集缩略图 200、越界/未知/不存在均 404）；前端经 `/api` 代理打通后端 8000
- [x] **纠正需求方向**：用户要的是「3D 影像作为对话输入接口」，不是独立画廊。落地第一版：`MedSlideshow.jsx`（`Slideshow3D` 顶部吸附幻灯片 + `Picker3D` 选择器）、`SliceViewer` 导出复用、`App.jsx` 在 5177 聊天顶部接入幻灯片 + 输入区「3D 影像」按钮
- [x] 验证：新文件 eslint clean、`npm run build` 通过；起后端 8000(skip-model)+前端 5177(dev:rag)，代理连通

**发现/结论**：
- 当前聊天上传仅支持 2D 位图（jpg/png 等）；3D 格式（nii/nii.gz/dcm/npy）浏览器无法渲染、模型吃 2D 帧，真实上传必须后端切片化。
- 幻灯片吸附用原生 CSS `scroll-snap`，缩放/透明度用 `scroll`+rAF 按距中心距离计算，松手自动吸附到正中。
- M3D 的 `.png` 实为 JPEG 字节，浏览器按内容嗅探正常显示。
- 8000 后端以 `DEMO_SKIP_MODEL_STARTUP=1` 运行（零显卡占用）；5173/5177 前端 dev server 已起。

**下一步**：
- 用户在 5177 看幻灯片第一版交互手感并反馈（卡片大小/缩放比/是否要居中卡 cine 播放等）。
- 确认真实上传格式（nii.gz/dcm/npy）与 Med_display 环境依赖，做「上传→后端切片→批次→模型提问」管线。

### 2026-06-03

**完成事项**：
- [x] 显卡 4/5 空闲后启动 `G9-V-Med-0417-49000`，跑通 `/table/ocr` 端到端测试，生成历史表格「血常规示例」
- [x] 表格电子化工作台新增原图点击放大预览：上传前预览图、历史缩略图、编辑器原图缩略图均可点击放大，便于对照 OCR 解析结果
- [x] 验证：`npm run build` 通过；当前 5177/8000/8100 端口均在监听

**发现/结论**：
- 首轮 OCR 链路可用，但识别质量仍一般：表头被泛化，首列医学项目名有丢失；需要继续优化 prompt 或评估专用表格 OCR。

**下一步**：
- 用真实医疗表格继续评估识别质量；优先改进表头、首列、合并单元格等结构保真。

### 2026-06-02

**完成事项**：
- [x] 落地「表格电子化（OCR）」模块：新增 `table_ocr.py`（解析模型输出为标准表格 + CSV 导出）、`serve_vllm.py` 新增 `table_docs` 表与 `/table/*` 全套接口、新增前端 `TableDigitizer.jsx` 工作台、`App.jsx` 任务 Tab 分流 + 深链 `?view=sheets`
- [x] 按用户要求先用当前在线多模态模型做 OCR（`/table/ocr` 调用前端选定模型）
- [x] 验证：`py_compile` 通过、`table_ocr` 解析自测通过（JSON/Markdown/HTML/兜底/CSV）、`npm run build` 通过、`TableDigitizer.jsx` lint clean
- [x] 落地「RAG 多语料库选择」：`serve_vllm.py` 新增 `RAG_CORPUS_REGISTRY`+`get_rag_retriever`+`GET /rag/corpora`，`/chat`、`/rag/retrieve` 动态校验语料库；`App.jsx` 新增语料库下拉（勾选 RAG 后显示，未就绪项 disabled）
- [x] 后端新增 `DEMO_SKIP_MODEL_STARTUP` 开关；以该开关起后端(8000)+前端 `dev:rag`(5177)，浏览器验收：语料库下拉（war_trauma/general_med）、表格电子化工作台均正常

**发现/结论**：
- 8 张 A800 全部被外部 `cardio_qwen3_5`（chenchi 的 3D-MLLM）8 卡全参训练占满（11:23 起约 5h），当前无在线 demo 多模态模型；用户确认不动该训练
- OCR 端到端联调与质量评估需等显卡空闲；模型不在线时 `/table/ocr` 已返回 503 明确提示
- 仓库确认：本地 `G9-V-Med-Demo` remote 为 `medical-visual`（非用户提到的私有 `medical-cursor-hub`）；用户选择在本地 `g9v_med` 原地重构

**下一步**：
- 显卡空闲后起多模态模型联调 OCR、评估识别质量，决定是否上专用 OCR 模型；同时起 embedding 恢复 RAG 真检索
- 接入第二个真实语料库时：在 `RAG_CORPUS_REGISTRY` 注册 + `get_rag_retriever` 接检索器（前端无需改动）

### 2026-05-20

**完成事项**：
- [x] 把 `serve_vllm.py` 的 `SYSTEM_PROMPT` 默认值替换为「九格多模态医学助手 / 证据化卡片」prompt
- [x] 新增 `TASK_MODE_PROMPTS` + `_compose_system_prompt`，`/chat` 接 `task_mode`，`_build_messages` 与两处 DB INSERT 全部带上 `task_mode`
- [x] DB migrate 新增 `task_mode` 列；`/history` 返回 `task_mode`；新增 `GET /task-modes` 注册表
- [x] 前端 `useSystemPrompt` 默认 `true`；新增 `taskModes/taskMode` 状态、`fetchTaskModes()`、handleTaskModeChange 联动 RAG
- [x] 输入框上方加任务 Tab UI（紫色高亮，含 RAG 徽标）；TextArea placeholder 跟随任务模式
- [x] 新增 `formatCardHeaders`，把 `【XXX】` 转为 h3；ReactMarkdown h3 识别 `【...】` 时渲染为左侧紫色色条 + 浅紫渐变背景的卡片头
- [x] assistant 元信息栏新增任务模式徽章（取 `taskModes` 中文 label）
- [x] `python -m py_compile serve_vllm.py` 通过；`npm run build` 通过；`App.jsx` 无 lint
- [x] 后端运维：kill 旧 daemon (PID 17557) → tmux `med-display-backend:1` 重启 `VLLM_GPUS=4,5 DEMO_DEFAULT_MODEL=0516-13000 python3 serve_vllm.py`，0516-13000 加载约 111s 完成
- [x] 端到端 `/chat task_mode=report` 验证：模型按【初步判断】【可见证据】【推理依据】【需要追问的信息】流式输出；DB 中 `task_mode='report'`、`use_system_prompt=1` 落库正确
- [x] 5173 隐藏深度搜索 Tab：新增 `filterAvailableTaskModes`，在 `ENABLE_RAG_DEMO=false` 时过滤 `deep_search`，避免「光开 prompt 不真 RAG」的乌龙
- [x] 启动 Qwen3-VL-Embedding-2B 到 GPU 7 / port 65507（`--max-model-len 8192` 规避 KV cache 不够）；`/rag/status embedding_service_ok=true`
- [x] 启动 5177 RAG 实验前端（`npm run dev:rag`，VITE_ENABLE_RAG_DEMO=true）
- [x] 端到端 `/chat task_mode=deep_search enable_rag=true rag_top_k=3` 真检索 + 真注入：命中第一卷战创伤救治、第11卷战创伤护理、第5卷耳鼻咽喉头颈部战创伤三段教材（score 0.86/0.86/0.85），模型按卡片格式回答

**下一步**：
- 浏览器端分别打开 5173（普通入口）与 5177（实验入口）核对 Tab 数量、卡片渲染、RAG 来源面板
- 评估「深度搜索」回答里的 [1][2] 引用是否需要前端做点击跳转到「检索来源」对应卡片
- 评估是否把 embedding 服务也用 deploy 脚本管理（当前是手动 tmux 启动）

---

### 2026-05-08

**完成事项**：
- [x] 在修改前提交 5173/5176 稳定版：`7d60796 分离九格原版与阿福对照端口`
- [x] 新建开发分支 `feature/war-trauma-rag-demo`
- [x] 新增 `war_trauma_rag.py`，复用战创伤教材 corpus、embedding 矩阵和 Qwen3-VL embedding 服务做 top-k 检索
- [x] 扩展 `serve_vllm.py`：`/chat` 默认关闭 RAG，开启时注入教材证据；新增 `/rag/status` 和 `/rag/retrieve`
- [x] 新增 `npm run dev:rag`，固定在 5177 启动 RAG 实验前端；普通 `npm run dev` 仍保持 5173 原版
- [x] 通过 Python 语法检查和前端 `npm run build`
- [x] 确认战创伤 RAG corpus 与 embedding 文件路径存在

**下一步**：
- 启动 5177 后手动验证 RAG 开关、检索来源展示和 5173 原版隔离。
- 在 embedding 服务可用时测试 `/rag/status`、`/rag/retrieve` 和 `/chat enable_rag=true`。

---

### 2026-05-06

**今日计划（2026-05-06 制定）**：
- [x] 尝试方案一：在前端中嵌入 `https://chat.antafu.com`，验证蚂蚁阿福是否可作为右侧页面展示
- [x] 明确阿福是否有公开 API 或可稳定代理的接入方式
- [x] 将左右分屏方案改为新增页面，不覆盖原来只使用九格模型的默认前端界面
- [x] 将代码修改、实验验证、下一步计划写入项目记录
- [x] 提交一版 git 记录

**完成事项**：
- [x] 在 `g9v_med/src/App.jsx` 中新增阿福对照页面，左侧为九格医学 Demo，右侧为蚂蚁阿福网站 iframe
- [x] 保留原九格单独模型页面：默认 `/` 仍显示原前端界面
- [x] 新增访问方式：`/antafu` 或 `?view=antafu` 显示九格 + 阿福左右对照页面
- [x] 新增 `VITE_ANTAFU_URL` 配置，默认指向 `https://chat.antafu.com`
- [x] 在九格侧边栏新增“打开阿福对照页”入口；在对照页右上角新增“九格单独页”和“新窗口打开”入口
- [x] 执行 `npm run build` 验证前端构建通过
- [x] 启动 Vite dev server，5173 已占用时自动切到 5174
- [x] 调研阿福公开入口与前端资源，未发现可直接接入的公开医学问答 API 文档；页面内存在 `/medigw/aqpc/chat/streamChat` 等内部接口
- [x] 按端口分离展示版本：5173 保留原九格页面且不显示阿福入口；5176 通过 `npm run dev:antafu` 启动阿福对照版
- [x] 停止多余临时前端服务，仅保留 5173 原版和 5176 对照版

**发现/结论**：
- 右侧 iframe 初次空白与 VPN 环境有关；用户关闭 VPN 后实测 `https://chat.antafu.com` 可在右侧正常显示。
- 当前功能定位为“新增阿福对照页面”，不是替换原九格单独模型页面；通过 `VITE_ENABLE_ANTAFU_COMPARE=true` 控制是否启用。
- 5173 使用普通 Vite 启动，不带 `VITE_ENABLE_ANTAFU_COMPARE`，因此保持原界面；5176 使用 `npm run dev:antafu` 启动，展示对照页能力。
- 构建时存在 Node.js 版本建议升级和 chunk 偏大警告，但未阻断构建。
- 阿福网页内部接口依赖登录/游客登录、XSRF、验证码/风控和同源策略，不建议作为稳定第三方 API 直接逆向接入。

**下一步**：
- 继续保留 5173 作为九格单独模型页面，使用 5176 做阿福对照演示。
- 若后续需要把阿福答案接入到自有 UI，再优先通过 `open.antaq.com` 或业务渠道确认是否能申请正式 API。
- 另行推进既有工程待办：API Key 认证、`App.jsx` 组件拆分、DB/图片存储优化。

---

### 2026-04-20

- [x] 将 vLLM 从 tp=2（双卡跑一个模型）改为 tp=1（每卡独立跑一个模型）
- [x] GPU 6 部署 `Qwen3.5-9B`（端口 8100），GPU 7 部署 `qwen3.5-9B-0410`（端口 8101）
- [x] 修改 `serve_vllm.py`：新增 `VLLM_0410_PORT` 支持；`qwen3.5-9B-0410` 改为外部模型指向 8101
- [x] 前端 Demo 验证通过：两个模型均可正常选择和对话
- [x] 独立 API 调用验证通过

**发现/结论**：
- 9B 模型单卡即可运行（占用约 74GB 显存，gpu-memory-utilization=0.9）
- 双模型并行无切换延迟，前端和 API 调用互不干扰

---

### 2026-04-15

- [x] 搭建项目记忆系统（`docs/todo.md`、`docs/changelog.md`、`docs/实验记录.md`、`.cursor/rules/project-memory.mdc`）

---

### 2026-04-14

- [x] 修复前端 Markdown 渲染问题（`remark-gfm`、加粗/空行处理、`ReactMarkdown` 组件补全）
- [x] 统一后端入口为 `serve_vllm.py`，`serve.py` 明确为备用
- [x] 新增 `requirements.txt`
- [x] vLLM 日志输出到文件 + `atexit` 退出清理
- [x] SQLite 启用 WAL 模式 + `busy_timeout` + 统一 `_db_connect()`
- [x] `deploy_demo.sh` 与 README 同步到 `serve_vllm.py`
- [x] 编写 `OPTIMIZATION_REPORT.md` 和 `OPTIMIZATION_CHANGELOG.md`

**发现/结论**：
- 双后端（`serve.py` / `serve_vllm.py`）大量重复逻辑，已明确分工但未合并公共层
- `session_context` 与 DB 双份状态问题仍存在
- 前端 `App.jsx` 1600+ 行单文件，需拆分

**下一步**：添加 API 认证、拆分前端组件

---

### 2026-03-21

- [x] 固化 0320 优化基线并补充同口径评测结果

---

### 2026-03-20

- [x] 适配 0320 模型版本

---

### 2026-03-12

- [x] 统一 think/system prompt 行为并恢复三段式输出

---

### 2026-02-09

- [x] 新增 auto-summarized title 功能
- [x] 更新 markdown template

---

### 2026-02-06

- [x] 前端按格式输出 markdown 形式
- [x] 格式输出，各模型都已配置好
- [x] 强制前端模板，qwen3VL/hulumed 跑通

---

### 2026-01-30

- [x] 修改前端滚动条 bug
- [x] 历史记录显示模型名

---

### 2026-01-29

- [x] 新添适配 hulumed 和 lingshu32B
- [x] init 初始版本，可以跑通 qwen3vl 和 9g

---

## 归档

> 超过 2 周的旧记录按周/月汇总后移到此处。

### 2026-01 ~ 2026-02 项目初建

- 搭建 FastAPI + React Demo 框架，实现多图上传、多轮对话、流式输出
- 适配 Qwen3VL、9G4B-V-Med、HuluMed-4B、Lingshu-32B 多个模型
- 前端 Markdown 格式化、自动标题、滚动条修复等 UI 优化
- 统一 think/system prompt 行为，恢复三段式输出

### 2026-03 模型迭代

- 适配 0320 模型版本
- 固化优化基线，补充同口径评测结果
