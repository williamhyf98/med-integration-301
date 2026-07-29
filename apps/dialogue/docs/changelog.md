# med-integration-301 代码变更日志

> **使用说明**：每次代码修改后在此文件顶部（本说明之后）插入新条目。
> 条目格式：日期、问题背景、代码修改（文件+要点）、验证结果。
> 条目间用 `---` 分隔。按日期倒序排列，只追加不删除。

---

## 2026-07-26 提升用户头像图标可见性

**问题背景**：用户头像图标原为透明底、无边框，在部分主题下不清晰。

**代码修改**：
- `apps/dialogue/frontend/src/App.jsx` — 用户头像增加品牌浅色圆形底、品牌边框、图标前景色和轻阴影；模型头像保持原样。

**验证结果**：Dialogue build 通过，5140 Vite HMR 生效。

---

## 2026-07-26 统一聊天瀑布流用户/模型消息背景透明度

**问题背景**：用户要求瀑布流中输入消息与模型回复使用相同背景透明度。

**代码修改**：
- `apps/dialogue/frontend/src/App.jsx` — 用户气泡背景由品牌色混合层改为与模型回复相同的 `var(--surface-card)`；保留用户气泡右下角形状和品牌边框，左右角色仍可区分。

**验证结果**：Dialogue build 通过，5140 Vite HMR 生效。

---

## 2026-07-26 模型配置隐藏内部名称，显示名作为唯一可见标识

**问题背景**：用户要求模型配置不再填写/展示“名称”，仅以显示名和 Model ID 标识；聊天模型下拉只显示显示名，且显示名不可重复。

**代码修改**：
- `apps/dialogue/backend/runtime_model_registry.py` — 新增公开创建契约：POST 不接受 `name`，由服务端根据显示名自动生成安全稳定的内部 ID；内部注册表仍持久化该 ID以保证请求路由和历史兼容。
- `apps/dialogue/backend/serve_vllm.py` — 模型配置响应增加 `internal_id`（兼容保留 `name`）；新增/修改时按 trim + Unicode casefold 检查显示名全局唯一，包括内置模型冲突；PUT body 禁止修改内部name；连接测试支持 `internal_id`。
- `apps/dialogue/frontend/src/ModelConfigManager.jsx` — 表单和表格移除内部名称；仅显示“显示名 / Model ID / API Base”等业务字段；CRUD、测试和恢复操作使用隐藏 `internal_id`。
- `apps/dialogue/frontend/src/App.jsx`、`SystemConfigDrawer.jsx` — 聊天栏和当前模型选择只显示后端 `display_name`，Select value仍使用内部 ID，确保修改显示名不会破坏历史或请求。
- `apps/dialogue/backend/tests/test_runtime_model_registry.py`、`apps/dialogue/docs/README_模型配置.md` — 增加自动ID、Unicode显示名、大小写/空白重复、内置冲突和修改冲突测试及契约说明。

**验证结果**：13项 unittest、后端 py_compile、前端定向 lint/build通过。重启5140/8010后在线验证：不传name创建成功并生成`runtime-*`内部ID；`/models`显示唯一显示名；重复显示名返回409；测试模型删除成功。

---

## 2026-07-26 聊天模型下拉改为直接匹配模型 API 注册表

**问题背景**：前端此前额外维护浏览器 localStorage“可选模型集合”，新建模型 API 配置后仍需再手工勾选一次，聊天栏与后端模型注册表可能不一致。

**代码修改**：
- `apps/dialogue/frontend/src/App.jsx` — 删除 `configuredModelNames`、localStorage 白名单及 reconcile 逻辑；聊天栏模型下拉直接使用 `/models` 返回列表。模型配置 CRUD 触发 `fetchAvailableModels()` 后，新模型自动出现、删除模型自动移除，当前模型不存在时回退默认/首个模型。
- `apps/dialogue/frontend/src/SystemConfigDrawer.jsx` — 移除重复的“聊天栏可选模型”多选层；当前模型从所有已注册模型选择，并明确聊天栏与“模型 API 配置”保持一致。
- `apps/dialogue/docs/README_模型配置.md`、`README_多源附件输入.md` — 更新为单一数据源说明。

**验证结果**：相关前端文件定向 lint、Dialogue build 通过；`/models` 已由模型配置 CRUD 在线验证即时更新，Vite HMR 生效。

---

## 2026-07-26 系统设置新增外部模型 API 配置管理

**问题背景**：用户要求在系统设置中直接新增/修改模型，配置 API Base、Model ID、API Key 等，并让聊天栏使用配置后的模型集合。

**代码修改**：
- `apps/dialogue/backend/runtime_model_registry.py` — 新增线程安全 JSON 注册表；严格校验模型名称、URL、Model ID、采样参数和 token 范围；API Key 原子写入权限 `0600` 文件，支持损坏文件降级、并发写和重启加载。
- `apps/dialogue/backend/serve_vllm.py` — `ModelEndpoint` 增加逐模型 API Key；客户端缓存按 `(api_base,key)` 隔离；所有模型调用和 `/models` 探测支持 Bearer Key。新增 `/model-configs` GET/POST/PUT/DELETE 和 `/model-configs/test`；启动时合并 runtime 模型，支持内置模型持久化覆盖/恢复；CRUD 后 `/models` 即时刷新。
- `apps/dialogue/frontend/src/ModelConfigManager.jsx`、`.css` — 系统配置模型页新增模型 API 表格、创建/编辑表单、密码保留/清除、连接测试、删除/恢复、Think与两组推荐推理参数。
- `apps/dialogue/frontend/src/SystemConfigDrawer.jsx` — 接入模型配置管理器；CRUD 后触发父层重新获取 `/models`。
- `apps/dialogue/frontend/src/App.jsx` — 修复未知运行时模型显示名回退，不再全部显示为 G9-V-Med；模型配置变化后自动 reconcile 聊天栏模型集合。
- `.gitignore` — 忽略 `runtime_model_registry.json` 及其临时文件。
- `apps/dialogue/backend/tests/test_runtime_model_registry.py`、`apps/dialogue/docs/README_模型配置.md` — CRUD、密钥脱敏、认证头、坏文件、并发、重启加载测试及使用说明。

**验证结果**：9 项 unittest、双环境 py_compile、前端定向 lint/build 通过。重启 5140/8010 后在线冒烟：新增模型→`/models`立即可见→连接测试命中远端 Model ID→修改显示名→删除，全部成功；API Key 未回显。

**安全说明**：注册表文件不进入 Git 且权限 0600，但模型管理 API 尚未有独立管理员鉴权；正式对外部署前必须补管理接口认证。

---

## 2026-07-28 移除历史图像张数限制

**问题背景**：用户希望恢复原先行为——会话历史中的旧图不做张数裁剪，也不再在系统配置中暴露该旋钮。

**代码修改**：
- 删除 `max_history_images` 配置字段、环境变量、`/runtime-config` 可写项，以及系统配置页「历史轮次最多保留图像数」。
- 删除 `_limit_ctx_history_images`；`/chat` 再次按会话上下文原样携带历史图像（与早期 med-integration-301 行为一致）。
- 保留 `max_dicom_frames_per_file` / `max_dicom_model_images` / `max_image_long_side` 不变。

---

## 2026-07-27 运行时增加图像长边与历史图像预算

**问题背景**：多轮 DICOM/图片对话易因历史图像叠加和过高分辨率撑爆上下文；需要可调的长边上限，以及「历史最多带几张图」的硬预算。

**代码修改**：
- `IngestionConfig` / `PUT|GET /runtime-config` 新增 `max_image_long_side`（默认 1600）与 `max_history_images`（默认 0）。
- 图像/DICOM 渲染路径按 `max_image_long_side` 缩放；`/chat` 在组消息前按 `max_history_images` 裁剪历史图（0 = 仅本轮）。
- 系统配置「图像与 DICOM 预算」四参数均附中文说明；修复 `_env_int` 对 `0` 误夹到 1 的问题。

---

## 2026-07-26 系统配置支持多模型集合；聊天栏恢复配置模型快速选择

**问题背景**：用户希望模型选择保留在聊天输入栏，但只展示在系统配置中配置好的多个模型；同时要求输入提示明确列出实际支持格式。

**代码修改**：
- `apps/dialogue/frontend/src/App.jsx` — 新增浏览器持久化 `configuredModelNames`（localStorage key `dialogue.configuredModels.v1`）；自动过滤后端已失效模型，无有效配置时默认全部模型，始终至少保留一个。当前模型被移出集合时复用 `handleModelSelect` 自动切换。聊天输入栏恢复紧凑 Select，仅展示配置模型。
- `apps/dialogue/frontend/src/SystemConfigDrawer.jsx` — 模型页新增“聊天栏可选模型”多选；当前模型下拉仅从配置集合选择；明确配置保存在当前浏览器。
- `apps/dialogue/frontend/src/AttachmentTray.jsx` — 输入提示改为“可通过左下角‘+’选择图片、DICOM、PDF、CDA/XML、JSON、文本/Markdown、ECG/WFDB 等资料，也可直接粘贴或拖入”；加号菜单说明同步。
- `apps/dialogue/docs/README_多源附件输入.md` — 更新模型集合与聊天栏快速选择说明。

**验证结果**：三个相关前端文件定向 lint、Dialogue build 通过；Vite HMR 在线。

---

## 2026-07-26 精简聊天输入区：单一加号输入，配置入口移至左侧栏

**问题背景**：用户要求移除聊天输入区的 Think、System Prompt、编辑、推理参数和独立“多源资料”按钮；所有输入统一走“+”，系统配置入口移到左侧栏。

**代码修改**：
- `apps/dialogue/frontend/src/AttachmentTray.jsx` — 新增 `UnifiedInputButton`：单一“+”菜单统一提供上传图片、多源资料、资料文件夹，以及实验版 3D 影像；复用现有附件解析上传逻辑和父层图片预览逻辑。
- `apps/dialogue/frontend/src/App.jsx` — 输入区移除 Think/System Prompt 快捷开关、“编辑”、“系统配置”、模型选择弹层、推理参数弹层、独立多源资料和3D按钮；保留任务 Tab、实验版 RAG、当前模型状态与发送/停止按钮。系统配置导航按钮移至左侧栏，折叠时显示齿轮图标。
- 删除旧独立 System Prompt Modal 及 `showPromptEditor/promptSaving/showAdvanced/showModelPicker` 等仅服务于旧快捷 UI 的状态；实际 Think、System Prompt、模型和推理参数能力仍由统一配置抽屉控制。
- `apps/dialogue/docs/README_多源附件输入.md` — 更新统一加号与左侧配置入口说明。

**验证结果**：相关组件定向 lint、Dialogue build 通过；5140/8010 持续在线，Vite HMR 已加载新前端。

---

## 2026-07-26 新增统一“系统配置”抽屉与 DICOM 运行时预算

**问题背景**：DICOM 多帧默认按 8 帧/文件截断，用户要求在配置界面统一管理该参数、模型选择、推理参数和不同任务的 System Prompt。

**代码修改**：
- `apps/dialogue/backend/ingestion/service.py` — `AttachmentService` 增加线程安全不可变配置快照与原子更新；解析批次和聊天图像收集在操作入口固定快照，避免并发更新导致一次请求内参数前后不一致。
- `apps/dialogue/backend/serve_vllm.py` — 新增 `GET /runtime-config` 与 `PUT /runtime-config`。运行时可调整 `max_dicom_frames_per_file`（1～64）和 `max_dicom_model_images`（1～256），严格拒绝未知字段/错误类型/越界；重启恢复环境变量默认。
- `apps/dialogue/frontend/src/SystemConfigDrawer.jsx` — 新增四页签统一配置抽屉：模型、推理参数、多源与 DICOM、任务 Prompt。模型选择复用统一加载逻辑；推理参数直接绑定聊天状态；DICOM 配置即时读写后端；任务 Prompt 按 task mode 读取/保存运行时覆盖。
- `apps/dialogue/frontend/src/App.jsx` — 新增“系统配置”齿轮入口和 `handleModelSelect`；原模型弹层与配置抽屉共用同一切换逻辑，避免参数行为分叉。
- `apps/dialogue/backend/tests/test_runtime_config_api.py`、`test_ingestion.py` — 增加 GET/PUT、非法参数、更新后抽帧/总预算、并发快照等测试。
- `apps/dialogue/docs/README_多源附件输入.md` — 增加配置界面、API 契约和运行时持久性说明。

**验证结果**：新增前端组件 lint、Dialogue build、后端 py_compile 通过。重启 5140/8010 后，经前端代理验证：GET 默认 `8/64`；PUT 更新为 `12/80` 立即生效；越界 65 返回 400；测试后恢复 `8/64`。实现代理补充了 API/并发测试，部署环境仍无 pytest。

---

## 2026-07-26 修复消息气泡中 DICOM 被误判为无浏览器预览

**问题背景**：后端已经生成并返回 DICOM PNG 预览，但发送消息时前端构造附件快照遗漏部分预览字段，用户点击消息气泡中的 DICOM 时出现“暂无浏览器预览”。

**代码修改**：
- `apps/dialogue/frontend/src/App.jsx` — 用户消息的附件快照保留 `relative_path / metadata / preview_kind / preview_url / model_image_count / byte_size` 等字段。
- `apps/dialogue/frontend/src/AttachmentTray.jsx` — `MessageAttachmentSummary` 遇到旧消息或字段不完整的附件快照时，按 `batch_id` 自动回查服务端 manifest，再决定预览类型；兼容修复前已存在的消息。

**验证结果**：新增前端文件 lint 与 Dialogue build 通过；运行中附件 API 返回 `dicom_ct / preview_kind=image / preview_url有效 / model_image_count=6`；经 5140 前端代理请求 DICOM preview 返回 `200 image/png`。

**使用提示**：浏览器里已有的 React 本地消息状态仍可能保留旧快照，刷新页面后会从历史 manifest 自动补齐。

---

## 2026-07-26 多源资料支持粘贴/拖拽；DICOM 派生帧进入模型视觉输入

**问题背景**：用户要求多源资料可直接通过复制粘贴、拖动文件/文件夹上传；DICOM 不能只做摘要或首帧预览，需要解析后作为模型输入。

**代码修改**：
- `apps/dialogue/frontend/src/attachmentUpload.js` — 统一按钮、粘贴、拖拽三种上传入口；支持 `webkitGetAsEntry()` 递归读取文件夹并保留相对路径，限制目录深度/文件数，浏览器不支持时回退 `dataTransfer.files`。
- `apps/dialogue/frontend/src/App.jsx` — 纯图片拖拽/粘贴保持原视觉输入；含目录或任一非图片资料时整批进入多源解析；纯文本粘贴不拦截。
- `apps/dialogue/frontend/src/AttachmentTray.jsx` — 复用统一上传函数，提示文案更新为选择/粘贴/拖入。
- `apps/dialogue/backend/ingestion/{models,parsers,service}.py` — DICOM 解析完整元数据和像素；单帧输出一张 PNG，多帧均匀抽帧；私有 manifest 保存受控 `model_image_refs`，公共 API 仅返回 `model_image_count`。新增每文件帧预算（默认8）和聊天总图预算（默认64），截断时显式记录帧索引与计数。
- `apps/dialogue/backend/serve_vllm.py` — 从服务端 manifest 安全收集全部 DICOM artifact 派生图，与普通上传图一起作为模型 `image_url`；全部 DICOM 摘要进入文本上下文。SQLite 仍只保存直接上传图片，避免重复保存 DICOM Base64。RAG 使用合并后的图像；M3D 分支不接收2D图时保留摘要并返回明确警告。
- `apps/dialogue/backend/tests/test_ingestion.py` — 增加单帧、多帧、彩色 DICOM、全部文件收集、总预算、公有契约不泄露私有 ref 等测试。

**验证结果**：实现代理环境 `19 passed`；部署环境 `py_compile`、多帧 DICOM功能冒烟、新增前端文件 lint、Dialogue build 均通过。重启 5140/8010 后，经前端 `/api/dialogue` 代理上传 6 帧合成 CT DICOM：状态 `ready`、`model_image_count=6`、索引 `[0,1,2,3,4,5]`。

**说明**：“全部解析”指每个上传 DICOM 均解析元数据和完整像素数组并形成摘要；视觉模型输入受上下文预算限制，超额帧均匀采样且不静默丢弃。

---

## 2026-07-26 Dialogue 新增独立多源附件摄取与聊天引用

**问题背景**：在 `feat/dialogue-multisource-input` 分支参考 med-mas 的多格式输入处理，为 Dialogue 聊天增加可独立运行的多源资料上传、解析、预览和模型上下文注入；不依赖 med-mas 运行服务，也不恢复遗留 DiagnosisWorkspace。

**代码修改**：
- `apps/dialogue/backend/ingestion/` — 新增独立附件模型、解析器和批次服务。支持 CDA/XML、JSON/`.xml1`、TXT/Markdown、PDF、普通图片、DICOM、aECG XML/WFDB；按文件降级，不因单文件失败终止整批。
- `apps/dialogue/backend/serve_vllm.py` — 新增 `POST /attachments/parse`、`GET /attachments/{batch_id}`、受控 preview API；`/chat` 新增 `attachment_batch_ids`，只从服务端 manifest 读取摘要并限制 12000 字符；消息表迁移 `attachments_json`，历史返回附件快照。
- `apps/dialogue/frontend/src/AttachmentTray.jsx` — 新增“多源资料”多文件/文件夹上传、进度/状态/警告、批次移除、文本/图片/DICOM/PDF受控预览、历史附件摘要。
- `apps/dialogue/frontend/src/App.jsx` — 接入附件托盘；解析中阻止发送；聊天提交附件批次 ID；用户消息气泡和历史兼容显示附件。
- `apps/dialogue/backend/tests/test_ingestion.py` — 覆盖文本/JSON/CDA/aECG、路径穿越、大小/数量限制、manifest/preview、批次降级、聊天摘要截断等。
- `apps/dialogue/{,backend/}requirements.txt`、`.gitignore` — 补解析可选依赖并忽略 `attachment_store`。
- `apps/dialogue/docs/README_多源附件输入.md` — API、格式、限制、配置、依赖与安全边界说明。

**验证结果**：新增前端组件 eslint clean；Dialogue `npm run build` 通过。部署 Python 环境 `py_compile` 通过；附件服务功能冒烟、FastAPI 上传/查询/预览端到端冒烟通过。已启动 Dialogue（5140/8010），经前端 `/api/dialogue` 代理上传本项目 Markdown 文档成功：artifact=`ready`、受控文本预览可读。实现代理环境曾完成 11 项 pytest；父级复核后新增 ECG 伴随文件用例，但当前部署环境未安装 pytest，未在该环境重跑完整测试。

**已知限制**：暂无 WSI/超声视频/扫描 PDF OCR；DICOM 仅首帧；aECG 未生成标准波形图；附件无删除/过期任务和用户所有权鉴权；正式对外前需补认证、租户隔离与更强的附件 Prompt Injection 检测。

---

## 2026-07-14 多源诊疗工作台：前端可查看病例原始数据（CDA 全文 + DICOM 影像）

**问题背景**：中栏只展示解析摘要，用户要能在前端「看这些病例数据」——查看 CDA 报告全文与 DICOM 影像（X光/超声）。

**环境**：`Med_display` 安装 `pydicom==3.0.2`（像素解码复用已有 Pillow/numpy）。已记入 `/local_data/work/yanchangdong/conda/ENVIRONMENT_REGISTRY.md`。

**代码修改**：
- `serve_vllm.py` — 新增 `_resolve_case_file`（防路径穿越）、`_dicom_meta`（stop_before_pixels 快读模态/帧数/尺寸/描述）、`_dicom_to_png_bytes`（帧→PNG：X光 MONOCHROME 归一化、超声多帧取帧；**压缩 JPEG 的 YBR 不二次转色**，仅未压缩 YBR 才 `convert_color_space`，修复超声偏绿）。新增 `GET /diagnosis/source-view`（CDA→完整文本 / 影像子目录→DICOM 文件+元数据列表）、`GET /diagnosis/dicom-frame`（指定帧转 PNG）。`_parse_case_dir` 每个 source 带 `rel`/`view_kind`/`files`。
- `g9v_med/src/DiagnosisWorkspace.jsx` — 摘要卡新增「查看原文/查看影像」；查看器 Modal：文本类显示 CDA 全文；影像类显示 DICOM 缩略图网格（`dicom-frame` frame=0）→ 点开大图 → 多帧超声带帧滑块。`caseData.server_case_id` 标记服务器病例可回读原文件；上传/样例回退展示摘要。

**验证结果**：`build`/`py_compile`/lint 通过。联调真实病例：入院记录全文 750 字；超声子目录列 33 个 DICOM（含帧数，如某序列 37 帧）；X光转 PNG 胸片清晰；超声彩色多普勒（黑底+橙/蓝血流）与灰阶扇形均正确（偏绿已修）；多帧切换生效。

---

## 2026-07-14 多源诊疗工作台：对齐真实 4 类病例目录 + 文件夹上传 + CDA/DICOM 解析

**问题背景**：多源资料需按真实病例目录 `/ultrafast_share/home/chenchi/data/cases/110000_01_01_0001` 的 4 大类（文书资料/检查报告/检验报告/医学影像）组织；前端上传需支持「直接选一个文件夹上传」。

**数据探明**：真实病例=4 顶层目录；文书/检查/检验为 HL7 CDA XML（标准库可提取 section 叙述 + observation 键值，入院记录含主诉/现病史/用药、X光/超声含所见、检验含结果值）；医学影像下含 X光/超声 DICOM(.dcm)、心电原始波形 XML。`pydicom` 环境缺失 → DICOM 首版按子目录计数降级。

**代码修改**：
- `serve_vllm.py` — 新增 `extract_cda_text`（CDA→可读文本，标准库 xml.etree）、`_parse_case_dir`（按 4 类归置：CDA 逐文件解析、影像子目录 DICOM/波形聚合降级）、`GET /diagnosis/cases`（列服务器病例）、`GET /diagnosis/sample-case`（读真实目录解析）、`POST /diagnosis/parse-sources`（上传文件夹/多文件→按 webkitRelativePath 顶层目录归类解析，DICOM 计数降级）。`DIAGNOSIS_CASES_BASE` 可配。
- `g9v_med/src/diagnosisSampleData.js` — `SOURCE_TYPES` 对齐 4 类（文书资料/检查报告/检验报告/医学影像 + 其他）；`SOURCE_TYPE_ALIAS`（image/dicom→medical_image 兼容旧样例）。
- `g9v_med/src/DiagnosisWorkspace.jsx` — 上传统一走后端解析（`ingestFiles`）：单类「+上传」按类别名归类、新增「📁 上传病例文件夹」（`webkitdirectory`，按相对路径保 4 类归置，DICOM 前端本地降级计数不传像素）；新增「🗂 加载服务器真实病例」（调 cases + sample-case）；类型显示/分组/生成入参统一 `normType` 归一。

**验证结果**：`npm run build` / `py_compile` / lint 均通过。联调：`sample-case` 解析真实病例 14 份资料正确归入 4 类（文书1/检查4/检验6/影像3），入院记录/检验/影像摘要可读；`parse-sources` 上传 2 份 CDA XML 归类+解析正确；用真实病例摘要 `generate-plan` 10.2s 出 9 小节方案，正确综合心梗恢复期/支架术后/多支病变/超声左房增大。

**说明**：DICOM 首版计数降级（无 pydicom，未解析像素）；心电原始波形 XML 降级；文件夹上传时 DICOM 不上传像素（前端本地按子目录聚合），仅上传 XML/文本，省带宽。「加载服务器真实病例」直接读服务器目录（含 DICOM 计数），无需上传大文件，最适合演示。

---

## 2026-07-14 新增「多源输入辅助诊疗智能体系统」工作台 + 入口

**问题背景**：需在「3D 影像画廊 / 战创伤辅助演示」旁新增入口，接入一个面向医生/比赛的「多源病例资料理解 + RAG 证据增强 + 诊疗方案生成」三栏工作台（非聊天页）。

**代码修改**：
- `serve_vllm.py` — 新增 `POST /diagnosis/generate-plan`：接收多源摘要 JSON（+ 主诉），可选 RAG 检索（复用 `get_rag_retriever`）注入证据，用当前模型按 9 个固定小标题生成结构化诊疗方案；返回 `{plan_markdown, rag_evidence[], model}`。新增 `DIAGNOSIS_SYSTEM_PROMPT` + `_diagnosis_build_user_prompt`。
- `g9v_med/src/diagnosisSampleData.js`（新）— 3 个样例病例（低钠危急值 / 胸部影像+DICOM降级 / 爆炸伤失血性休克+战创伤RAG），含分源摘要、离线预设方案、RAG 证据；`SOURCE_TYPES` / `PLAN_SECTIONS`。
- `g9v_med/src/DiagnosisWorkspace.jsx`（新）— 三栏工作台整页组件：顶部栏（系统名/病例/模型选择/状态徽章/新建·生成·导出）、左「多源资料」（按类型分组上传、状态徽章、纳入勾选、DICOM/PDF 降级提示）、中「分源摘要」（可编辑、关键异常高亮、可信度/时间标签）、右「诊疗方案（按小标题拆卡、风险段前置红色）+ 生成前检查 + RAG 证据卡」。状态机 EMPTY/INPUT_READY/PARSING/SUMMARY_READY/GENERATING/DONE/ERROR；生成优先真实调后端，失败回退样例预设；支持复制/导出 md。
- `g9v_med/src/App.jsx` — import + `showDiagnosis` 状态 + `?view=diagnosis` 深链 + 侧栏按钮「多源辅助诊疗工作台」（战创伤入口下方）+ 整页渲染分支（传 `models`/`defaultModel`/`onExit`）。

**验证结果**：`npm run build` 通过、无 lint 错误、`py_compile` 通过。后端联调（远程 122B）：低钠样例无 RAG 8.2s / 9 小节完整；战创伤样例带 RAG 8.2s / 9 小节 + 命中 3 条真实教材证据（score 0.78–0.81）、风险段前置。

**说明**：首版按「单病例、多资料、可演示、可复现」闭环；病例 CRUD/上传/parse 等 REST 接口前端以本地状态 mock，仅方案生成走真实模型 + RAG。DICOM/PDF/Word/XML 首版降级提示（建议转文本/PNG 关键帧）。模型未稳定输出 [1][2] 回指，但 RAG 证据在右侧独立卡片展示。

---

## 2026-07-14 修复多图「复用输入」与 Think 思维链显示

**问题背景**：用户反馈 ① 2 张图时「复用输入」无法复用图片；② Think 模式不能正确显示思维链。

**根因**：
1. 发送时气泡里的图是 `blob:` URL，复用逻辑只处理 `data:`，多图/当前会话复用被跳过。
2. 远端 122B 开 Think 时不把 reasoning 放独立字段，而是写在 `content` 里且**只有 `</think>`、没有 `<think>`**；前端 `parseThinkBlock` 找不到开标签就把整段当答案。

**代码修改**：
- `g9v_med/src/App.jsx` — `handleReuseInput` 支持 `blob:`/`data:`/http；补 `originFileObj`+`thumbUrl`；预览兜底；`parseThinkBlock` 支持无开标签格式 + 流式 enableThink；`isThinkingPhase` 按 `</think>` 判断。
- `serve_vllm.py` — `normalize_think_markers` 落库前补 `<think>`；`strip_think` 正确去掉「仅有 `</think>`」的思考段。

**验证结果**：`parseThinkBlock` 远端样例可拆出思考/答案；`strip_think` 只留最终答案；`py_compile` 通过；后端已重启。请刷新前端验收。

---

## 2026-07-13 默认 Max Tokens=128K；任务模式生效 SP 同步到边栏 System Prompt

**问题背景**：用户要求前端默认 Max Tokens 改为 128K；并确认切换「健康问答 / 战创伤诊断」等是否用不同默认 prompt——若是，要反映到边栏 System Prompt。

**结论**：是。后端 `_compose_system_prompt` = 全局 `SYSTEM_PROMPT` + `TASK_MODE_PROMPTS[task_mode]`。原先边栏只编辑基础 SP，看不到任务追加段。

**代码修改**：
- `g9v_med/src/App.jsx` — `FALLBACK_MAX_TOKENS/THINK=131072`；选模型不再用 recommended 覆盖 Max Tokens；切换任务时 `fetchSystemPrompt(taskMode)`；编辑器标题/说明显示当前任务；保存时带 `task_mode`。
- `serve_vllm.py` — `GET /system-prompt?task_mode=` 返回合成后的生效 SP；`PUT` 可按 `task_mode` 写入运行时覆盖 `TASK_MODE_SYSTEM_OVERRIDES`（仅该任务，重启恢复）。

**验证结果**：`py_compile` 通过；`general` 与 `war_trauma_diag` 的 `/system-prompt` 尾部任务段不同；按任务 PUT 覆盖互不影响；后端已重启清测试覆盖。

**备注**：远端 122B `max_model_len=8192` 时后端仍会按上下文截断 `max_tokens`；UI 默认显示 128K 便于长上下文模型。

---

## 2026-07-12 修复 RAG：重拉 embedding 服务（65507）

**问题背景**：用户反馈 RAG 检索 failed。

**原因**：`/rag/status` 显示 `embedding_service_ok=false`，`Connection refused`。语料与向量文件均在，但 `qwen3-vl-embedding`（端口 65507）自 2026-06-20 EngineDead 后未再起。

**处理**：在 tmux `rag-emb:emb` 用 GPU6 重起  
`CUDA_VISIBLE_DEVICES=6 ... --port 65507 --runner pooling --gpu-memory-utilization 0.3 --max-model-len 8192`。

**验证结果**：`embedding_service_ok=true`；`/rag/retrieve` 返回 3 条；远程 122B + `enable_rag=true` 流式问答通过（含 `rag_sources`）。

---

## 2026-07-12 默认模型改为远程 122B；说明前端启动慢因预加载本地 GPU 模型

**问题背景**：用户反馈前端启动很慢，并要求默认模型改为远程 122B。

**原因**：不是加载历史数据（`/sessions` 约 70ms）。页面初始化会 `preloadModel(默认模型)` → `POST /models/load`。默认若是本机受管模型（如 `9B-burn-continue`/`0516-13000`），会向 GPU 池冷启动 vLLM，实测约 100s+，UI 显示「正在加载模型…」并禁用发送。远程外挂只需探测远端 `/models`，约 10ms。

**代码修改**：
- `g9v_med/src/App.jsx` — `preferredDefault` / fallback 默认统一为 `Qwen3.5-122B-A10B-stage3-16k-ckpt212`
- `serve_vllm.py` — `DEMO_DEFAULT_MODEL` 默认值改为同上；后端以 `DEMO_DEFAULT_MODEL=...122B...` + `DEMO_SKIP_MODEL_STARTUP=1` 重启

**验证结果**：`/models` 的 `default_model` 与列表首项为 `122B-stage3-ckpt212`；`/models/load` 该模型约 **0.011s** 返回 `ready`。已清理此前误预加载留下的孤儿 vLLM（8143/8144）。

---

## 2026-07-12 接入 node47:8000 远程 vLLM（122B-stage3-ckpt212）到问答前端

**问题背景**：用户要求把 `10.31.112.47:8000` 上的 vLLM 接到问答系统前端可选模型。探测远端当前服务为 `Qwen3.5-122B-A10B-stage3-16k-ckpt212`（非旧 397B），`max_model_len=8192`。

**代码修改**：
- `serve_vllm.py` — `MODELS` 新增远程外挂 `Qwen3.5-122B-A10B-stage3-16k-ckpt212`（`api_base=http://10.31.112.47:8000/v1`，可用 `VLLM_122B_API_BASE` / `VLLM_122B_MODEL_ID` 覆盖）；`recommended_max_tokens=4096`；展示名 `122B-stage3-ckpt212`。旧 397B 条目保留。
- `g9v_med/src/App.jsx` — `MODEL_NAME_ALIAS` 与 fallback 模型列表同步追加该远程模型。

**验证结果**：
- 远端 `/v1/models`、直连 chat completions 正常。
- 本机后端以 `DEMO_SKIP_MODEL_STARTUP=1` 重启（tmux `med-3d:backend`，本机 GPU 满载不预热本地模型）；`/models` 与 5173/5177 `/api/models` 均可见 `122B-stage3-ckpt212`。
- `/chat` 选该模型流式问答通过：失血性休克一句话解释正确返回（约 0.8s）。

---

## 2026-07-06 汇总战创伤模块状态形成专项 README

**问题背景**：用户要求汇总当前状态形成 README。

**产出**：新增 `docs/README_战创伤综合救治系统.md`——战创伤模块总说明（不覆盖项目根 README）。涵盖：系统全貌（业务/能力/评测三支柱）、访问入口（5173稳定版/5177实验版/默认模型/端口）、演示系统三视图（分析过程/决策视图/模型对比）+ 阶梯条 + 瀑布流 + 真实数据驱动、后端端点与启停命令、数据与训练（真实数据/mock/prompt v2 规范/二段重排脚本）、评测体系（rubric v3 三套 + 分数）、docs 文件索引、快速开始。系统命名建议「战创智链 / TraumaChain」（待确认）。

---

## 2026-07-05 战创伤演示新增「模型对比」视图（本方 vs GPT-5.5 并行流式）

**问题背景**：用户要在演示中加入本方模型与 GPT-5.5 的对比——两边并行同时开始跑，通过输出差异展现本方优势。

**代码修改**（`g9v_med/src/WarTraumaDemo.jsx`）：
- `viewMode` 新增 `compare`（header 第三个切换按钮「模型对比」）；compare 模式下隐藏流转/阶梯条等，只渲染对比面板。
- 新增 `MODEL_COMPARE` 数据：本方=真实 `wse_0000`「伤员发生地」五段完整输出（评分 [90,92,90,88,90,92]/总90）；GPT-5.5=构造的代表性劣化输出（四段、笼统未按 MARCH、漏「低体温/颅脑」、无明确伤标/去向、缺安全禁忌段；评分 [78,52,60,55,58,40]/总63）——贴合 Rubric v3 实测的 RAG-GT≈90 vs gpt-5.5=63。
- `ModelCompare` 组件：双栏同题，`Promise.all` 并行流式（GPT 内容单薄先完成、本方详尽持续输出，视觉即显差异），完成后每栏并列 Rubric v3 六维度评分条 + 要点(✓/✗)，底部优势结论（领先 +27，差距集中在 B 阶段流程 / F 安全禁忌）。

**验证结果**：`eslint` clean、`npm run build` 通过。dev server HMR 生效，5173/5177 `?view=war-trauma` → 右上「模型对比」→「开始并行对比」。

**说明**：GPT-5.5 侧为**代表性对照输出**（依据评测结论构造典型短板），非实时调用 GPT API；如需真实 API 实时对比需接入 key 与后端路由，可另做。

**追加（同日）**：对比面板顶部增加「共同输入」卡（创面图缩略图 + 伤情描述 + 场景/阶段标注），直观体现「同一输入喂入两模型」。`ModelCompare` 加 `cmpInput*` 样式；`eslint`/`build` 通过。

---

## 2026-07-05 新增「战创伤综合救治」一页说明幻灯片（HTML）

**问题背景**：用户要结合评测体系与演示系统，形成一页战创伤综合救治的 PPT 说明。

**产出**：`docs/war_trauma_overview.html`——自包含 16:9 单页幻灯片（1280×720），三栏结构：① 业务主线（分级救治四级阶梯 Ⅰ→Ⅳ + 白金十分钟/黄金一小时 + 同一伤员五场景流转 + 检伤/分类/处置/后送作业循环）；② 系统能力（多模态感知→融合→分诊后送 + 五段结构化输出 MARCH/START/ABCDE + 伤标红黄绿 + 分析过程/瀑布流呈现）；③ 评测体系（三套评测 + Rubric v3 六维度 + 单轮区分度条形 RAG-GT≈90/gpt-5.5 63/gemini 50/qwen 49 + 串联通关 gpt50%≫其它0%）；底部「真实GT→训练→演示→评测→迭代」闭环 + 关键数字（5阶段/6维度/3层次）。

**说明**：服务器无中文字体且无法联网安装，chromium 无头截图为方块，未产出 PNG；HTML 在本地浏览器打开中文正常，可全屏/Ctrl+P 导出 PDF 或截图贴入 PPT。

---

## 2026-07-05 5173 稳定版精简：任务仅留健康问答/战创伤诊断 + 隐藏3D画廊 + 新增战创伤诊断任务

**问题背景**：5173 部署稳定版——输入框只保留「健康问答」「战创伤诊断」，隐去「报告解读/药盒识别/深度搜索/表格电子化」与「3D 影像画廊」，两任务默认采用不同 system prompt；5177 实验版不受影响。

**代码修改**：
- `g9v_med/src/App.jsx`：新增 `VITE_STABLE_DEMO` flag + `STABLE_TASK_IDS=['general','war_trauma_diag']`；`filterAvailableTaskModes` 稳定版按白名单固定顺序取任务（后端未注册的用 fallback 补，保证两任务都在）；`FALLBACK_TASK_MODES` 新增 `war_trauma_diag`；3D 影像画廊侧栏按钮与 `?view=gallery3d` 深链在稳定版隐藏（战创伤辅助演示入口保留）。
- `serve_vllm.py`：`TASK_MODE_PROMPTS` + `TASK_MODE_META` 新增 `war_trauma_diag`（战创伤诊断：图像判读→伤情评估→处置建议(MARCH/ABCDE)→分类后送→安全禁忌）。system prompt 由 `_compose_system_prompt(base, task_mode)` 按任务追加不同 addon（general vs war_trauma_diag），故两任务默认 SP 不同。
- `g9v_med/package.json`：`dev` 脚本改为 `VITE_STABLE_DEMO=true vite`（5173=稳定版）；新增 `dev:full`（不带 flag 的完整版）；`dev:rag`(5177)/`dev:antafu`(5176) 不变，保持全功能。

**验证结果**：`npm run build` 通过、`serve_vllm.py` `py_compile` 通过；改动区无 eslint 错误（App.jsx 既有 `node` 未用告警为历史遗留、与本次无关）。

**默认模型 + 重启（2026-07-05 已执行）**：
- 前端 `App.jsx`：`preferredDefault` 与 fallback 增加稳定版分支——`STABLE_DEMO ? '0516-13000' : 'G9-V-Med-0417-49000'`（5177 仍 `9B-burn-continue`）。
- 重启 5173：kill 游离 `npm run dev` 进程后 `setsid nohup npm run dev -- --host 0.0.0.0 --port 5173`（带 `VITE_STABLE_DEMO=true`，新 pid 就绪）。
- 重启 8000：在 tmux `med-3d:backend` 发 Ctrl-C 停旧 `serve_vllm`，再以 `VLLM_GPUS=4,5 DEMO_DEFAULT_MODEL=0516-13000 M3D_SERVICE_URL=... VLLM_LOG_DIR=... VLLM_PYTHON=...` 重启。
- 验证：`/models` 与 5173 `/api/models` 的 `default_model=0516-13000`；`/task-modes` 含 `war_trauma_diag`；`/vllm/status` `current_model=0516-13000, vllm_ready=True`（GPU 4,5 加载完成，无报错）。GPU6 的 RAG embedding(65507) 未受影响；5177 实验入口不受影响。

---

## 2026-07-03 战创伤数据「二、阶段流程处置」自动化重排（MARCH/START/ABCDE）

**问题背景**：用户希望自动化把二段各分项归整到「1. 按X方式进行处理」下的 (a)(b)(c)… 子项（给了 MARCH 目标格式：（a）**大出血**（**M**assive hemorrhage）：…）。

**处理**：新增脚本 `docs/wse_sec2_reorg.py`。通用框架识别——MARCH(独有词 Massive/Respiration/Hypothermia)、ABCDE(独有词 Breathing/Disability/Exposure)、START(标题以 START 开头)；框架名/字母/中文全部从原文提取，非框架行(接收复评/伤标与后送/损伤控制复苏等)保留为独立编号项。**只改二段**。

**关键修正**：① 初版误把重伤救治组的 **ABCDE** 当 MARCH（Airway/Circulation 两框架共有），Breathing/Disability/Exposure 漏抓——改为按独有词判定框架；② START 的「伤标与分流」正文含 "START" 字样导致误并入子项——改为仅按标题(冒号前)判定。

**验证结果**：全量 1932 条转换（MARCH 540 / ABCDE 458 / START 540 / 其它 394 保持原样）；完整性校验：其它段改动 0、二段正文丢失 0、仅二段变化 1538。输出 `/tmp/train_sft_sec2_reorg.jsonl`（最终落盘位置待用户指定）。方法已补入 `docs/war_trauma_prompt_v2.md` 第五·补节。

---

## 2026-07-03 战创伤 Prompt/输出 v2 规范（前端展示度优化，全 user）

**问题背景**：用户三点要求——① 保留自然语言五段 + 新增结构化摘要（写进 prompt、按阶段适配、prompt 全放 user 不用 system）；② 去除图像判读的训练自评句；③ 按阶段采用不同检查框架（MARCH/START/ABCDE/围手术期/洗消）规整第二段。

**处理与产出**：新增 `docs/war_trauma_prompt_v2.md`——阶段→检查框架映射、阶段→结构化摘要字段（按阶段适配）、全 user 的 prompt 模板与各阶段实例、assistant v2 六段目标格式（五段自然语言 + 六结构化摘要 JSON，含 MARCH/START 两个目标示例）、落地路径与前端衔接。生成器/规则升级脚本 `/tmp/wse_build_v2.py`（映射表 + `build_user_v2` + `strip_selfeval` + `build_summary`）。真实样本验证：去自评生效、user prompt 按阶段填充框架+摘要字段生效、摘要通用字段规则提取生效。

**关键工程判断**：需求2（去自评）+ 摘要通用字段（伤标/去向/优先级/严重程度/一句话）可纯规则升级现有 1932 条；需求1（完整摘要的阶段特异字段、伤部/伤类）与需求3（第二段框架化内容，现有全为 MARCH）属**内容改动，须用 v2 user prompt 重新生成 assistant**——切忌只规则改标题（会造成「标题 START、内容 MARCH」不一致）。

**验证结果**：脚本在 伤员发生地/野战分类场/重伤救治组/手术组 4 阶段样本验证通过；纯文档 + 脚本，无前端代码改动。旧 `war_trauma_system_prompt.md` 顶部加注指向 v2。

---

## 2026-07-03 战创伤训练用 System Prompt 提炼

**问题背景**：用户希望据真实数据 `wound_stage_eval` 总结一套 system prompt 作为模型训练输入。

**处理与产出**：新增 `docs/war_trauma_system_prompt.md`。基于全量 1932 条统计（角色开头归并后 1 种、输出格式 1 种、assistant 五段标题 1 种、各阶段任务各自固定），把每条 user prompt 里重复的「角色/阶段任务/输入约定/输出五段格式/判读约束」上提为统一 System Prompt，user 仅保留可变的「阶段+可见伤情+图片」。含：System Prompt 全文、精简 User 模板、SFT messages 结构、与前端解析契约对齐说明。

**关键发现**：prompt 要求标题（图像/影像判读、本阶段处置措施）与 assistant 实际输出标题（图像判读、阶段流程处置）不一致；文档 System Prompt 采用 assistant 实际标题（训练目标一致），并建议二者统一。

**验证结果**：纯文档产出，无代码改动。前端已按该五段格式解析，全量实测覆盖率 100%。

---

## 2026-07-03 战创伤演示接入真实训练数据（wound_stage_eval）驱动

**问题背景**：用户提供真实训练/预期输出数据 `/ultrafast_share/home/chenchi/wound_stage_eval_train_sft_promptlite_ct4`（1932 条 SFT + 1388 张创面图），要求结合实际数据优化并在演示系统展示真实的输入输出。

**数据分析**：该数据为「伤口分期评估」——单张创面图 + 军医角色 prompt（含**阶段**：伤员发生地/野战分类场/重伤救治组/收容处置组/手术组）+ **固定五段输出**（一图像判读 / 二阶段流程处置(MARCH) / 三伤情特异处置 / 四分类·伤标·后送去向 / 五安全禁忌）。伤标红807/绿705/黄420。**同一伤员跨阶段存在**（如 wse_0000：伤员发生地→野战分类场→重伤救治组，去向串联至手术组），完美对应演示的「同一伤员多场景流转」。

**数据接入**（脚本 `/tmp/wse_extract.py`，一次性）：
- 抽取 wse_0000 三个连续阶段（真实创面图+真实五段输出）+ 一条真实手术组样本 → `g9v_med/src/warTraumaMockData.js`（`WSE_STAGE_SAMPLES`，含 image/description/taskReq/output/triage/dest）。
- 拷 3 张真实创面图到 `g9v_med/public/war_trauma/`。手术组真实样本本身即「本场景无图像输入，依据交接信息判断」，故无图与真实一致。

**代码修改**（`g9v_med/src/WarTraumaDemo.jsx`）：
- **模态聚焦创面照片**：主模态「伤情图像」→「创面照片」（`core`），演示只回放/分析创面图；心电图/DR 降为可选扩展、不再显示示例缩略图（删 `svgURL`/`MOCK_PREVIEW`）。
- **真实五段解析**：新增 `parseSections`（一二三四…）、`parseTriageKey`（N色伤标→red/yellow/green）、`parseDest`（建议去向）；`toReportMd` 支持「一、小节」转 markdown 标题。删除旧 `parseAssessmentCards`/`detectTriage`/`isStart` 与手写 `MOCK_MODALITY`/`buildMockAssessment`。
- **真实数据回放**：`runMockFlow` 按当前场景取 `WSE_STAGE_SAMPLES`，创面照片感知节点流式输出「一、图像判读」，随后流式输出完整真实五段。
- **派生映射**：`dispSection`=二阶段流程处置→立即处置大卡；`triage`=真实伤标；`dest`=真实去向；顶部状态条第三项由「首要风险」改为「后送去向」（真实去向，衔接场景流转）；`topRisk` 改由三/四小节派生（用于历史存档）。
- **评估分析**=完整真实五段 markdown；**场景任务文案**：场景面板显示各阶段真实「任务要求」；场景推进（handleNextScene）载入该阶段真实伤情描述，`DEFAULT_DESC`=伤员发生地真实伤情。

**验证结果**：`eslint` clean、`npm run build` 通过（5.87s），3 张真实创面图已入 dist。演示现回放真实模型数据：同一伤员 wse_0000 沿 发生地(红标→野战分类场)→野战分类场(红标→重伤救治组)→重伤救治组(红标→手术组)→手术组 流转，每阶段真实创面图 + 真实五段输出。未提交。

**备注**：如需覆盖更多样本/伤员，重跑 `/tmp/wse_extract.py` 调整选取即可；后端 `/war-trauma/analyze` 的 prompt 与输出格式后续可对齐真实五段以便真机联调。

---

## 2026-07-01 战创伤演示改为「同一伤员多场景流转」瀑布流

**问题背景**：用户澄清——不是「一例一例」（多个伤员），而是**同一个 case（伤员）沿分级救治阶梯在多个场景间流转**，每次是「进入下一个场景」而非「完成一例」。契合《规则》「逐级优化、连续继承」的分级救治。

**代码修改**（`g9v_med/src/WarTraumaDemo.jsx`）：
- 语义改为「场景流转」：`rounds` 存该伤员已流转的场景阶段（含 `scene`/`level`）；`handleNextScene()` 归档当前场景 → `resetRun` + 继承描述（同一伤员）+ 清空影像 + 沿 `SCENES` 顺序 `setScene(nextSceneId)` 进入下一场景；`handleNewCase()` 清空整条救治链路、描述复位 `DEFAULT_DESC`、场景回首个，用于换新伤员。
- 派生 `sceneOrder/curSceneIdx/nextSceneId/nextSceneLabel/isLastScene/passedEchelons`。
- 按钮：`done` 时非末场景显示「进入下一场景：<下一场景> ↓」+ 次要「新建伤员」；末场景显示链路完成提示 + 「新建伤员」主按钮。
- 阶梯条体现流转进度：已流转过的阶梯显示绿色「✓ 已处置」，当前阶梯高亮，未到淡显（`passedEchelons` + `flowStepPassed/flowLevelPassed/flowDone`）。
- `RoundArchive` 折叠卡头改为「序号 · 场景名 · 阶梯级别 · 分诊 · 首要风险 · 时间」；当前场景标记改为「场景名 · N级救治 · 当前场景·处置中」。
- `DEFAULT_DESC` 提为模块常量供初始化与新建伤员复用；新增 `roundLevelTag/roundLevel2/nextBtns/nextBtnGhost` 样式。

**验证结果**：`eslint` clean、`npm run build` 通过（5.39s）。同一伤员沿 伤员发生地(Ⅰ)→野战分类场(Ⅱ)→重伤救治组(Ⅱ)→手术组(Ⅲ) 逐场景流转，历史场景归档为折叠卡向上累积。未提交。

**备注**：当前 Mock 各场景分析内容相同（未按场景差异化），如需各救治阶梯呈现不同处置重点可后续增强 MOCK 数据。

---

## 2026-07-01 战创伤演示接入《战伤救治规则(2024)》业务流程

**问题背景**：用户提供《战伤救治规则（2024年版）》（`docs/资料.docx`），要求结合该文档与当前流程梳理业务流程，并在演示系统中展示与业务流程的结合。

**处理与产出**：
- **文档接入**：`docs/资料.docx` 已存服务器（用户上传）；服务器无 pandoc/python-docx，用 Python 标准库 `zipfile`+`re` 提取 `word/document.xml` 文本 → `docs/资料.txt`（42 万字，《战伤救治规则》全文）。
- **业务流程梳理**：新增 `docs/战伤救治业务流程.md`——分级救治四级阶梯（Ⅰ战现场急救/白金十分钟 → Ⅱ早期救治/黄金一小时 → Ⅲ专科治疗/6h → Ⅳ康复）+ 作业循环（检伤→分类→救治→后送）+ 时效救治 + 演示场景→阶梯映射 + 系统 AI 能力与业务流程结合点。

**代码修改**（`g9v_med/src/WarTraumaDemo.jsx`）：
- 新增 `CARE_ECHELONS`（四级阶梯：级别/名称/时效/救治范围/机构）、`SCENE_ECHELON`（场景→阶梯：伤员发生地→Ⅰ，野战分类场/重伤救治组→Ⅱ，手术组→Ⅲ）、`levelOfScene()`。
- 页面顶部新增「战伤救治规则(2024)·分级救治流程」阶梯条（`flow*` 样式）：横向 Ⅰ→Ⅱ→Ⅲ→Ⅳ 卡片（时效/范围/机构），按当前场景高亮所处救治级别（含「当前」角标、时效橙色强调），可折叠（`flowCollapsed`）；底部一行「AI 辅助贯穿：多模态检伤→智能分类→处置建议→后送分类」。
- 场景选择项加阶梯级别小徽标（`sceneEch`）。

**验证结果**：`eslint` clean、`npm run build` 通过（5.90s）。阶梯条为纯新增，不影响既有分析/评估流程。未提交（工作区改动）。

---

## 2026-06-30 战创伤「多模态分析过程」改名 + 整体折叠

**问题背景**：用户要求把「模型分析过程」改名「多模态分析过程」；折叠粒度从「每个模态各自折叠」改为「整个分析过程整体折叠」。

**代码修改**（均在 `g9v_med/src/WarTraumaDemo.jsx`）：
- 标题「模型分析过程」→「多模态分析过程」。
- 折叠状态由 per-modality 的 `perceiveOpen` 改为整体 `processCollapsed`（`done` 时自动折叠，`resetRun` 重置）；移除感知节点的单独折叠按钮与 `mkey`。
- 区块头加整体折叠按钮（`done` 显示「展开过程 ▾ / 收起过程 ▴」）。折叠态显示各模态结论摘要（色点 + 模态名 + 结论，`cotSummary` 系列样式）；展开态显示完整时间线（输入→逐模态感知带缩略图+分析文本→融合）。
- 流式（analyzing/assessing）保持展开以呈现过程，结束后整体收起为结论摘要。

**验证结果**：`eslint` clean、`npm run build` 通过（5.58s）。未提交。

---

## 2026-06-30 战创伤「分析过程」感知节点结束后深度折叠（仅留结论）

**问题背景**：用户要求模型影像分析过程结束后自动折叠，且缩略图也一并收起，只保留最核心的结论，点开再看影像与分析。

**代码修改**（均在 `g9v_med/src/WarTraumaDemo.jsx`）：
- 新增 `perceiveOpen` 状态（`{[modalityKey]: bool}`，默认全折叠），`resetRun` 时清空；`chainSteps` 感知节点补 `mkey`。
- 感知节点三态渲染：① 流式中（`thinking`）显示缩略图 + 扫描线 + 流式分析文本；② `done` 折叠（默认）只显示结论 + 「查看影像与分析 ▾」；③ `done` 展开显示缩略图 + 完整分析文本 + 结论 + 「收起影像与分析 ▴」。即分析结束后连缩略图一起收起，仅留结论，点开可回看。复用 `S.toggleBtn`。

**验证结果**：`eslint` clean、`npm run build` 通过（5.82s）。未提交。

---

## 2026-06-30 战创伤「结构化评估」改为「评估分析」并以 markdown 流式输出

**问题背景**：用户希望把「结构化评估」改名「评估分析」，并以 markdown 形式输出，像 chat 模型一样（连续报告而非并排卡片）。

**代码修改**（均在 `g9v_med/src/WarTraumaDemo.jsx`）：
- **改名 + markdown 渲染**：原「结构化评估」三张卡片栅格（`structCards` + `AdviceCard`）改为单区块「评估分析」，用 `ReactMarkdown` 流式渲染完整 `assessment` 文本；新增 `toReportMd()` 把模型输出的 `【小节】` 转成 markdown 三级标题，连同列表/粗体渲染成 chat 式报告，流式时带打字光标。
- **新增报告样式**：`.wt-report`（h2/h3 左蓝边小标题、列表、`strong` 青色）与 `S.report`。
- **清理卡片体系**：删除不再使用的 `CARD_THEME`/`cardThemeFor`/`isMarch`/`isEvac`/`structRank`/`structCards`/`AdviceCard` 及一批死样式（`primaryGrid`/`secondaryGrid`/`adviceCard*`/`adviceCardMuted`/`priorityTag`/`cardGrid`/`fusionChip*`）。保留 `isStart`（顶部状态条分诊识别仍用）。
- **保留**：顶部状态条（分诊/后送/首要风险速览）与「立即处置」大卡（顶部重点）未动；故处置内容会同时出现在「立即处置」大卡与「评估分析」全文中（速览 + 完整报告的分层，如需去重可后续调整）。

**验证结果**：`eslint` clean、`npm run build` 通过（5.60s）。未提交。

---

## 2026-06-29 战创伤「分析过程」感知节点加入模态可视化

**问题背景**：用户要求在感知分析过程中也加上模态可视化——让「分析过程」视图里每个感知节点能看到模型正在分析的影像。

**代码修改**（均在 `g9v_med/src/WarTraumaDemo.jsx`）：
- 感知节点（`chainSteps` 的 `m-*`）新增 `img` 字段：用户上传图优先，否则演示模式取 `MOCK_PREVIEW`。
- 感知节点渲染改为左图右文：左侧 138px 缩略图（左下角模态色标签），右侧流式分析文本 + 结论；非感知节点（输入/融合）维持纯文本。
- 流式扫描动画：分析中（`thinking`）在缩略图上叠加自上而下移动的蓝色扫描线（`@keyframes wtscan` / `.wt-scan`），配合右侧打字光标，呈现「模型盯着影像边看边分析」。
- 新增 `cotPerceive/cotThumbWrap/cotThumb/cotThumbTag/cotPerceiveText` 样式。

**验证结果**：`eslint` clean、`npm run build` 通过（6.38s）。未提交。

---

## 2026-06-29 战创伤「思维链」改名为「分析过程」+ 演示模态示例缩略图

**问题背景**：用户要求把「思维链」文案改成「分析过程」，并在模态输入区增加一些 mock 的模态输入显示（演示时不上传也能看到示例图）。

**代码修改**（均在 `g9v_med/src/WarTraumaDemo.jsx`）：
- **改名**：用户可见文案「思维链」→「分析过程」（切换按钮 + 区块标题「模型分析过程」）。`viewMode` 内部值仍为 `cot`，不动逻辑。
- **演示模态示例缩略图**：新增 `svgURL()` 与 `MOCK_PREVIEW`（内联 SVG data URL：伤情创面 / ECG 绿色波形 / DR 胸片，自包含无需外部资源）。演示模式下模态输入框未上传时默认显示对应示例缩略图，右上「示例」角标 + 框下「● 示例数据 / 内置示例数据」说明；用户点击仍可上传真实图覆盖（`isMock` 时隐藏删除按钮）。新增 `mockTag`/`mockNote` 样式，有图时上传框边框转实线。
- 「分析过程」首节点「接收伤情输入」补充展示接收到的模态标签。

**验证结果**：`eslint` clean、`npm run build` 通过（6.48s）。未提交（延续工作区改动）。

---

## 2026-06-29 战创伤演示系统新增「思维链」视图（融合推理以下直接暴露结构化结果）

**问题背景**：在已提交的决策视图（commit f28043a）基础上，用户希望「用类似思维链的方式展示效果」。随后进一步要求：「多模态融合推理以下生成的部分都不要用思维链方式，直接暴露出来」——即思维链只承载感知/融合的推理过程，最终结论与处置/评估改回结构化卡片直接呈现。

**代码修改**（均在 `g9v_med/src/WarTraumaDemo.jsx`）：
- **视图切换**：新增 `viewMode` 状态（`cot` 思维链 / `decision` 决策视图），默认思维链；header 右上角加分段切换按钮（`viewToggle`）。
- **思维链（截断到融合）**：派生 `chainSteps` 仅含 ① 接收输入 → ② 逐模态感知（流式 `r.text` + 完成结论）→ ③ 多模态融合推理。竖直 rail + 圆点节点逐步出现，思考中节点圆点呼吸动画（`@keyframes wtpulse`/`.wt-pulse`）+ 打字光标。移除原先把各推理小节/最终结论也做成思维链节点的逻辑（含 `final`/`md` 节点死分支与 `cotFinal*` 样式）。
- **融合以下直接暴露**：顶部状态条（最终结论）、立即处置大卡、结构化评估三块改为**两视图通用**（去掉 `viewMode === 'decision'` 限制）；证据链仍仅决策视图显示（思维链已含感知过程）。于是思维链视图形态为：思维链(感知+融合) → 状态条 → 立即处置 → 结构化评估 → 输入详情(折叠)。
- **编号去序号化**：两视图复用同一批块会导致数字编号跳号，故把 sectionIndex/bigBadge 的数字（1–5）改为语义图标（入/急/证/评/入），两视图下都自然。
- 复用既有 SSE/Mock 事件管线，不改后端。

**验证结果**：`eslint` clean、`npm run build` 通过（6.55s）。本版未提交（保留为工作区改动，供查看效果后再决定）。

---

## 2026-06-29 战创伤演示系统版式重构（急救决策认知路径）

**问题背景**：用户给出详细版式建议——顶部红色区域太重；最重要的不是输入而是「现在该做什么」；多模态独立分析像中间结果；底部卡片太多、配色太杂。要求按急救决策路径重排，并收敛配色。

**代码修改**（均在 `g9v_med/src/WarTraumaDemo.jsx`）：
- **页面顺序重排**（idle 时仅显示输入区；分析后依次）：① 顶部状态条 → ② 立即处置 → ③ 证据链 → ④ 结构化评估 → ⑤ 输入详情（默认折叠在底部）。移除原顶部 Hero 大块（融合判断长文 + 模态 chips + 必做动作三栏）。
- **① 顶部状态条**：低高度单行，左「分诊结论 红色/Immediate ｜ 后送优先级 最高 ｜ 首要风险 失血性休克」、右「研判完成 ｜ 证据 N 项 ｜ 置信度 高」。仅分诊用红色（`triage.color`），新增 `TRIAGE.priority`、`topRisk`(取风险卡首条)、`evidenceCount`(各模态发现数求和)、`phaseLabel`。
- **② 立即处置（最强主体）**：把「处置措施」从底部卡片提升为页顶青色大卡（`bigAction`/`bigInner`），Mock 处置措施改为分时段（**0–2 分钟** / **2–10 分钟** / **转运前确认**），用 `.wt-act` 样式把粗体时段渲染成青色小标题。
- **③ 证据链**（原「多模态独立分析」改名）：流式阶段仍展示各模态分析过程卡（保留流式观感）；完成后转为紧凑表格「模态 ｜ 关键发现 ｜ 支持结论」。新增 MOCK 各模态 `support` 字段与 `deriveSupport()` 回退；`evidenceRows` 驱动表格；模态色点 `MODAL_COLOR`。可整体收起。
- **④ 结构化评估**：底部卡片从 6 张精简为 3 张核心（MARCH / START / 后送建议），统一白底卡、仅标题小图标变色；删除「重点」分组、`primaryGrid/secondaryGrid/CARD_PRIORITY/PRIMARY_CARDS` 与 `AdviceCard` 的 primary 渐变；「综合结论」「风险提示」不再单独成卡（风险并入状态条、处置并入大卡）。
- **配色收敛**：处置=青(#0e9e9e)、信息/证据=蓝、分诊/风险=红，紫/橙基本弃用（CARD_THEME 后送改蓝、START 改红仅图标）。
- **清理**：移除 `expanded` 状态与相关 setter、`cleanBullets()`、`done` 时自动折叠证据链的逻辑；输入表单抽为 `inputBody` 供 idle 顶部与折叠底部复用。

**验证结果**：`eslint` clean、`npm run build` 通过（6.42s）。IDE 内置浏览器隔离环境访问不到本机 5177，未截图，均为前端结构/CSS 改动。

---

## 2026-06-29 战创伤演示系统亮色主题 + 输入区可手动收起

**问题背景**：用户反馈两点——① 输入区点「修改输入」展开后没有按钮再收起回去；② 整体深色背景希望改成亮色。

**代码修改**（均在 `g9v_med/src/WarTraumaDemo.jsx`）：
- **输入区可手动收起**：`Section` 组件新增 `extra` 头部右侧插槽；输入信息（第 1 区）在 `phase !== 'idle'`（即已分析过、有结果可回看）时显示「收起 ▴」按钮，点击 `setInputCollapsed(true)` 折回一行概要，与「修改输入」形成展开/收起闭环。
- **整体改为亮色主题**：重写 `S` 样式对象与 `CSS` 配色——页面背景改浅色径向渐变（白→#eef3fb→#e4ecf7）、正文 ink `#2a3a52`、卡片/面板白底 + 浅边框 `#e2e8f2` + 柔和阴影；header/输入概要/折叠按钮/上传框/分析卡/结论框/建议卡全部转浅色，分诊色条与主题色徽标保持高饱和（亮底上更聚焦）。新增 `INK/INK_SOFT/LINE/CARD_BG/SOFT_SHADOW` 常量统一配色。
- **对比度修正**：次要建议卡正文色由深色主题残留的 `#aebccf` 改为 `#566884`，避免浅底上字过淡。

**验证结果**：`eslint` clean、`npm run build` 通过（6.09s）。IDE 内置浏览器运行在隔离环境无法访问本机 5177，未做截图核验，配色为纯 CSS 改动。

---

## 2026-06-29 战创伤演示系统视觉层级重构（凸显重点、降噪）

**问题背景**：用户反馈整体「凌乱」、缺少焦点——所有区块同等视觉权重平铺。目标是建立清晰层级、突出关键信息。

**代码修改**（均在 `g9v_med/src/WarTraumaDemo.jsx`）：
- **决策摘要 Hero（唯一焦点）**：把原「顶部结论条」与「多模态融合判断卡」合并为页顶单一 Hero——分诊结论色条（红/黄/绿/黑 + Immediate + 优先后送）+ 融合判断正文 + 模态结论 chips + 右侧「必做动作」三栏（立即处置/后送/首要风险，取各对应卡片首条要点，`firstBullet()` 提取）。移除分散的独立融合卡与旧 globalBar。
- **次要信息折叠**：分析开始即折叠输入区为一行概要（场景+模态+「修改输入」按钮，`inputCollapsed`）；分析完成（`done`）自动折叠「多模态独立分析」为结论 chips 条（`analysisCollapsed`，可「展开明细」）。分析进行中保持展开以展示流式过程。
- **处置卡片分组突出**：新增 `CARD_PRIORITY`/`PRIMARY_CARDS`，抽出 `AdviceCard` 组件；「处置措施/风险提示」为重点卡（更大、主题色渐变底、`重点`角标、2 列大栅格），其余（START/MARCH/后送/综合）为次要卡（更小、弱化、4 列栅格）。流式光标按解析顺序最后一张卡定位（`streamingTitle`，避免排序后错位）。

**验证结果**：`eslint` clean、`npm run build` 通过。层级变为：决策摘要 Hero（焦点）→ 输入（折叠概要）→ 独立分析（证据，完成后折叠）→ 处置建议（重点卡突出）。

---

## 2026-06-29 战创伤演示系统 UI 增强（全局结论条 / 融合判断卡 / 上传解析状态）

**问题背景**：用户要求突出系统核心能力与结论可读性，优先做 3 项：① 顶部红色全局分诊结论条；② 多模态融合判断卡片；③ 上传框分析完成后显示缩略图/文件名/解析状态/关键发现数。

**代码修改**（均在 `g9v_med/src/WarTraumaDemo.jsx`）：
- 顶部全局结论条：新增 `TRIAGE` 等级映射 + `detectTriage()`（从【START分类】卡片文本识别 红/黄/绿/黑），在 body 顶部按等级配色渲染「分诊结论 · 红色 / Immediate / 优先后送」横条，右侧显示融合证据数与阶段状态。
- 多模态融合判断卡片：派生 `doneModalities` 与 `fusionText`（优先取【综合结论】，否则拼接各模态结论），在「独立分析」与「结构化建议」之间插入高亮渐变卡片（核心能力标识 + 融合判断正文 + 各模态结论 chips）。
- 上传框解析状态：新增 `countFindings()`，`modality_done` 时算出关键发现数存入 `modalityResults[key].findings`；上传框完成态加绿色边框 + 角标「✓ N 项发现」，框下显示文件名（无上传则「内置示例数据」）、`● 解析完成`、`N 项关键发现`；解析中显示蓝色「解析中…」。

**验证结果**：`eslint` clean、`npm run build` 通过。Mock 与真实链路共用同一渲染派生逻辑，HMR 自动生效。

---

## 2026-06-29 战创伤演示系统新增「演示模式(Mock)」

**问题背景**：线上 8000 旧代码且 GPU 紧张，真实模型不一定随时可用；需要点「模型分析」即可用本地模拟数据把整个流程（逐模态流式分析→折叠留结论→6 卡片处置建议）完整演示一遍。

**代码修改**：
- `g9v_med/src/WarTraumaDemo.jsx` — 新增 `mockMode` 开关（默认开）、`MOCK_MODALITY` 固定模态数据、`buildMockAssessment()`（按场景/已选模态生成 6 小节文本）、`runMockFlow()`+`emitStream()`（用 setTimeout 复用同一套 `handleEvent` 事件协议模拟流式：meta→modality(start/token/done)→assessment(start/token)→done）；`handleAnalyze` 在 mock 时走本地模拟；`handleStop` 可中断 mock；UI 加「演示模式(Mock)」复选框（开启时禁用模型下拉），mock 下无需上传即可分析。未选图片时模拟全部 3 个模态，选了则模拟已选模态。

**验证结果**：`eslint` clean、`npm run build` 通过。5177 dev server HMR 自动生效，点「模型分析」即流式演示全流程。

---

## 2026-06-29 新增「战创伤辅助演示系统」（多模态感知 + 结构化处置卡片）

**问题背景**：用户要按设计稿升级战创伤辅助演示系统。原前端无此页面。新交互：① 输入区改为「当前场景（伤员发生地/野战分类场/重伤救治组/手术组）+ 情况描述文本 + 三模态输入（伤情图像/心电图/DR）」；② 点「模型分析」后**逐模态流式**生成感知分析（分析文本+结论），分析完成后**隐藏分析、仅保留结论**；③ 随后流式生成结构化伤情评估与处置建议，**每个部分以卡片呈现**。新建独立分支 `feature/war-trauma-assist-demo`。

**代码修改**：
- `serve_vllm.py` — 新增战创伤常量（`WAR_TRAUMA_SCENES` 4 场景上下文、`WAR_TRAUMA_MODALITIES` 3 模态、`WAR_TRAUMA_MODALITY_INSTRUCTION` 分析+结论两段指令、`WAR_TRAUMA_ASSESSMENT_INSTRUCTION` 6 小节卡片指令）；新增 `_extract_conclusion()`（从「结论：」抽取，回退末段）；新增 SSE 编排端点 `POST /war-trauma/analyze`：先逐模态调多模态模型流式输出（事件 `modality_start`/`token(scope=modality)`/`modality_done` 带 conclusion），再把各模态结论+场景+描述喂给模型流式输出结构化评估（`assessment_start`/`token(scope=assessment)`/`done`）。复用 `_ensure_vllm_for_model`/`_get_client`/`process_image`/`pil_to_base64`，`enable_thinking=False`。
- `g9v_med/src/WarTraumaDemo.jsx`（新）— 深蓝仪表盘整页：场景选择、情况描述、三模态上传（带预览/删除）、模型下拉、模型分析/停止按钮；SSE 解析（fetch+reader）；多模态独立分析区（流式分析文本，完成后折叠仅留结论，可「查看分析过程」展开）；结构化处置建议区按 `parseAssessmentCards` 把【小节】拆成 6 张带配色卡片，流式增长，ReactMarkdown 渲染。
- `g9v_med/src/App.jsx` — 引入 `WarTraumaDemo`；新增 `showWarTrauma` 状态、`?view=war-trauma` 深链、侧栏「战创伤辅助演示」入口、早返回渲染整页。

**验证结果**：
- `py_compile serve_vllm.py` 通过；前端 `npm run build` 通过、`WarTraumaDemo.jsx`/`App.jsx` 无 lint。
- 端到端实测（隔离测试后端 8001 / GPU7 / 模型 `9B-burn-continue`，合成 injury+ecg 图）：SSE 事件序列正确（meta→2×modality(start/token/done)→assessment(start/token)→done→[DONE]）；逐模态结论抽取正确（创面"中重度创伤"、心电图"室性心动过速"）；结构化评估输出齐 6 小节【MARCH评估/START分类/处置措施/后送建议/综合结论/风险提示】，内容综合了出血+室速+野战分类场景（START 判红色）。测试后端已关闭、GPU7 已释放，未触碰线上 8000。

**备注**：线上 8000 后端为旧代码、且 GPU4 当前近满（池 4,5 难加载 TP≥1 多模态模型）。要在 5177 实际使用，需重启 8000 后端加载新代码并确保池内有空卡（或把 `VLLM_GPUS` 指到空闲卡如 7）。本次未擅自重启线上服务。

---

## 2026-06-15 重构 vLLM 管理为「GPU 池 + LRU 队列」多实例并行

**问题背景**：原 `VLLMManager` 是「单槽位、固定端口 8100」——同一时刻只跑一个受管模型，换模型即顶替旧模型（要等 1-2 分钟重载）；并行只能靠手动给模型配独立端口（如之前给 Burn-4B 配 8103）。用户要求改成**队列/池**语义：默认一个 GPU 池（不指定时 2 张卡），每模型默认占 1 张卡，池有空卡就在空卡上起新模型、旧模型保持在线；池满才按 LRU 淘汰最久未用的模型腾卡。这样短时间内切回最近用过的模型可秒回、无需重载。并把本机模型统一为受管（远程 397B 仍为外部）。

**代码修改**（均在 `serve_vllm.py`）：
- 常量：`VLLM_GPUS` 默认 `"4"`→`"4,5"`（GPU 池，逗号分隔）；新增 `VLLM_POOL_PORT_BASE`（默认 8140，受管实例动态端口基址）；移除 `VLLM_0410/49000/BURN4B` 三个固定端口常量。
- `VLLMModelSpec.tensor_parallel_size` 默认 `2`→`1`（每模型默认 1 卡）；`Lingshu-32B` 保留 TP=2（占 2 池卡）并去掉硬编码 `gpus="0,1"`；`qwen3.5-9B-0410` 加入受管 `VLLM_MODEL_SPECS`。
- **重写 `VLLMManager` 为多实例池管理器**：`_instances{model→(port,gpus,proc,last_used,ready)}`；`_pool_gpus` 来自 `VLLM_GPUS`；新增 `_free_gpus/_alloc_port/_health_port`、`ensure()`（快路径复用已加载实例并刷新 LRU；慢路径在锁内分配空卡、池满则 `_evict_until_free` 按 `last_used` 升序淘汰、`_start_instance` 独立端口+独立 GPU 起 vLLM）、`_stop_instance`、`stop(model=None)`（停单个/全部）、`loaded_models()`/`endpoint_for()`/`pool_gpus`/`current_model`/`is_ready`/`log_path`。删除旧 `start/stop/adopt_existing/_health_check/_kill_port_users`。
- 模型端点 `MODELS` 中 0410/49000/Burn-4B 的 `api_base` 改为占位（`VLLM_API_BASE`），加载时由管理器回填为该实例真实动态端口（`http://127.0.0.1:<port>/v1`）。
- 路由/端点改为走池：`_ensure_vllm_for_model`（受管模型 `vllm_manager.ensure()`）、`/models/load`（已加载即秒回 ready，否则后台 `ensure`）、`/models/unload`（支持卸载单个或全部）、`/vllm/status`（新增 `pool_gpus`、`loaded_models`）、startup（改为后台非阻塞加载默认模型，不再 adopt/阻塞）。`/translate`、`/rerun-case` 两个辅助端点改为先 `_ensure_vllm_for_model` 再取动态 `api_base`。

**验证结果**（池=GPU4,5）：
- py_compile 通过；后端非阻塞启动，HTTP 秒起，默认模型后台加载。
- 选模型1（9B-burn-continue）→ 占 GPU4（33.7GB），GPU5 空闲。
- 选模型2（Burn-4B）→ 落到空闲 GPU5（33.8GB），**9B 仍在 GPU4 且 ready，未被顶替**，两者并行。
- 选模型3（Qwen3.5-9B）池满 → 日志 `池满，LRU 淘汰最久未用模型 '9B-burn-continue' (gpus=4)` → Qwen3.5-9B 占 GPU4、Burn-4B 留 GPU5。
- 切回仍在显存的 Burn-4B：`/models/load` **0.025s** 返回 ready（不重载）；对 Burn-4B 发消息经动态端口 8141 正确生成中文。

**备注**：embedding(GPU6,65507) 与 M3D(GPU7,8200) 不在池内、不受影响；想并行更多模型就把 `VLLM_GPUS` 配更多卡。Lingshu-32B 占 2 池卡（加载时会占满 2 张卡的池）。LRU 淘汰会终止被淘汰模型的在途请求（队列语义的固有取舍）。

---

## 2026-06-15 Burn-4B 改为独立端口并行部署 + 对话验证通过

**问题背景**：用户要验证 Burn-4B 能否正常部署/对话，并要求让它与 `9B-burn-continue` **并行常驻**（不互相顶替）。原先 Burn-4B 走受管单槽位 8100，加载它会卸载 9B；且验证时多次被 5177 默认回切 9B 顶掉。故改为「外部模型 + 独立端口」模式（仿 `qwen3.5-9B-0410`→8101、`G9-V-Med-0417-49000`→8102）。

**代码修改**：
- `serve_vllm.py` — 新增 `VLLM_BURN4B_PORT`（默认 8103）/`VLLM_BURN4B_API_BASE`；把 `MODELS["Burn-4B"].api_base` 从 `VLLM_API_BASE`(8100) 改为 `VLLM_BURN4B_API_BASE`(8103)。仍保留 `VLLM_MODEL_SPECS["Burn-4B"]`（供 `_ensure_vllm_for_model` 用 `spec.path` 做 expected_id 匹配；因 `api_base != VLLM_API_BASE`，不会触发 8100 单槽位管理器）。

**运维变更（非代码）**：
- 新起专用 Burn-4B vLLM：tmux `burn4b:vllm`，`CUDA_VISIBLE_DEVICES=7`（与 M3D 共用 GPU7，启动前 GPU7 空闲 64.5GB），端口 8103，TP=1，`--max-model-len 16384`，`--gpu-memory-utilization 0.3`，`--reasoning-parser qwen3`，Med_display 的 vllm。
- adopt 重启后端拾起 8103 配置：`kill -9` 旧后端使 8100(9B) 孤儿存活 → 以 `DEMO_DEFAULT_MODEL=9B-burn-continue VLLM_BURN4B_PORT=8103` 重启 → 再次 `Adopted existing vLLM as 9B-burn-continue`，9B 不卸载。

**验证结果**：
- 专用 vLLM 成功从组装目录加载：3 个权重分片读取正常（软链接组装目录有效），模型占 8.61GiB，KV cache 11.29GiB/92400 tokens，CUDA graph 捕获完成，8103 服务 `/local_data/medical/models/Burn-4B`。
- 并行确认：8100=`9B-burn-continue`(ready) 与 8103=`Burn-4B` 同时在线；GPU4/5=9B(各35GB)、GPU6=embedding、GPU7=M3D+Burn-4B(共约42GB)。
- 对话实测：① 经 8000 非 RAG，`model=Burn-4B` 生成正确中文（"你好，我是Qwen3.5……高血压的常见症状包括头晕、头痛、心悸……"，无 SP 时用基座身份）；② 经 5177 `/api/chat` `model=Burn-4B`+`enable_rag=true&task_mode=deep_search`，命中 3 条战创伤教材来源，按【初步判断】【可见证据】【推理依据】证据化卡片格式生成 303 字、有教材依据的回答。

**备注**：专用 Burn-4B（8103）是手动 tmux 进程（同 0410/49000 模式），后端重启不会自动拉起它；如需常驻守护需另写脚本。日志见 `runtime_logs/vllm/burn4b-dedicated-*.log`。

---

## 2026-06-15 新增 Burn-4B 模型（拆分目录组装 + adopt 重启保活 9B）

**问题背景**：用户要求把 `/ultrafast_share/home/vie/xr_0610_ckpt/burn-4B` 也加入 demo，命名 `Burn-4B`。排查发现该模型目录**被拆开**：顶层 `burn-4B/` 只有 config/tokenizer/`model.safetensors.index.json`（无权重分片），真正的 3 个权重分片（共 10.35GB，与 index `total_size` 一致）在子目录 `burn-4B/checkpoint-104/`（且 checkpoint-104 内无 config/tokenizer）——两个目录都无法被 vLLM 单独加载。架构为同族 4B：`Qwen3_5ForConditionalGeneration`/qwen3_5/linear_attention，hidden_size 2560、vision depth 24、tie_word_embeddings=true。

**代码修改**：
- `serve_vllm.py` — `VLLM_MODEL_SPECS` + `MODELS` 各新增 `Burn-4B`（path/model_id 指向组装目录 `/local_data/medical/models/Burn-4B`，默认 spec TP=2，受管 8100）。
- `g9v_med/src/App.jsx` — fallback 模型列表追加 `Burn-4B`。

**运维变更（非代码）**：
- 组装可加载目录 `/local_data/medical/models/Burn-4B/`：用软链接把顶层 `burn-4B/` 的 config/tokenizer/index 与 `checkpoint-104/` 的 3 个权重分片拼到一处（**不修改 vie 的原始目录**）。校验：3 个权重软链均可解析、大小 4.96+4.99+0.40=10.35GB 与 index `total_size` 10349929472 一致，文件集与已验证可加载的 `9B-burn-continue` 一致。
- 用 **adopt 方式重启后端**保活已加载模型：`kill -9` 旧后端（其管理的 8100 vLLM 因 `setsid` 成孤儿进程继续存活）→ 以 `DEMO_DEFAULT_MODEL=9B-burn-continue` 重启 → startup 钩子 `adopt_existing` 直接接管 8100（日志 `Adopted existing vLLM as 9B-burn-continue`），`9B-burn-continue` 全程未卸载/重载（GPU4/5 各 35GB 不变）。

**验证结果**：
- `py_compile serve_vllm.py` 通过；App.jsx 无新增 lint。
- `/models` 含 `Burn-4B`（共 10 个）；`vllm/status` `current=9B-burn-continue, ready=true`；5177 `/api/models` 代理可见 `Burn-4B`；M3D 3D 路由 `/volume/list` 200；GPU 占用不变（4/5=9B，6=embedding，7=M3D）。
- `Burn-4B` 仅注册为可选项、**未加载**（受管单 8100 实例，加载它会顶替 9B；用户按需在 UI 选择即加载）。已做静态完整性校验，未做运行时加载（避免顶掉在用的 9B）。

**备注**：组装目录用的是软链接，若 vie 后续完成下载把权重合并回顶层或清理 `checkpoint-104`，软链会失效，届时可改注册路径为顶层 `burn-4B/` 或重做组装。

---

## 2026-06-15 新增 9B-burn-continue 模型（burn checkpoint）

**问题背景**：用户提供 `burn-9B:/ultrafast_share/home/vie/xr_0610_ckpt/burn`（其中 `/ultrafast_share` 为共享存储，node12 可直接访问）的新 checkpoint，要求在 demo 中注册为 `9B-burn-continue` 并启动带 RAG 的前端界面。

**代码修改**：
- `serve_vllm.py` — `VLLM_MODEL_SPECS` 新增 `9B-burn-continue`（path=`/ultrafast_share/home/vie/xr_0610_ckpt/burn`，沿用默认 spec：TP=2 / max_model_len=32768 / gpu_memory_utilization=0.40 / reasoning_parser=qwen3）；`MODELS` 新增对应 `ModelEndpoint`（api_base=`VLLM_API_BASE`→8100，model_id=权重路径，recommended_max_tokens=4096）。
- `g9v_med/src/App.jsx` — 前端 fallback 模型列表追加 `9B-burn-continue`（仅后端不可用时兜底用）；并把默认选中模型按入口区分：5177 RAG 入口（`ENABLE_RAG_DEMO=true`）默认落到 `9B-burn-continue`（已受管加载于 8100，开页即可用），5173 普通入口仍保持 `G9-V-Med-0417-49000`。

**架构兼容性确认**：该权重 config 与现有 `0516-13000` 逐字一致（`Qwen3_5ForConditionalGeneration` / model_type `qwen3_5` / linear_attention 混合层 / transformers 4.57.0.dev0）；Med_display 的 vLLM `0.17.2rc1.dev195` + transformers `5.3.0` 已能服务该族模型。

**验证结果**：
- `py_compile serve_vllm.py` 通过；编辑文件无新增 lint（仅既有 basedpyright import 基线告警）。
- 重启 8000 后端（`DEMO_SKIP_MODEL_STARTUP=1`、`VLLM_GPUS=4,5`、保留 `M3D_SERVICE_URL=http://127.0.0.1:8200`），`/models` 返回含 `9B-burn-continue`。
- `POST /models/load model=9B-burn-continue` 后台加载成功：vLLM 在 GPU 4/5（TP=2，各约 35GB）就绪，`vllm_ready=true`；首问非 RAG 生成正确中文（「失血性休克是指因大量出血导致循环血量急剧减少……」）。
- 启动 embedding 服务（GPU6，端口 65507，`qwen3-vl-embedding`），`/rag/status` `embedding_service_ok=true`；经 5177 `/api/chat` 用新模型 + `enable_rag=true&task_mode=deep_search` 实测，SSE 先返回 `rag_sources`（命中第一卷战创伤休克 chunk，score 0.85）再流式生成。
- M3D 3D 路由保持可用（`/volume/list` 200，M3D 仍在 GPU7）。

**备注**：后端仍以 `DEMO_SKIP_MODEL_STARTUP=1` 运行，模型按需 `/models/load` 或 UI 选择即加载；本次为及时演示已预载 `9B-burn-continue`。`9B-burn-continue` 与既有模型共用 8100 管理端口，切换其它模型会顶替它（单 vLLM 管理实例）。

---

## 2026-06-12 M3D 服务化启动脚本 + Picker 历史上传复用 + 前端通路验收

**问题背景**：6/9 的 M3D MVP 闭环跑通后，8000/8200 服务隔日已停（进程不在）；且 `Picker3D` 刷新后看不到历史上传的 volume（只能重新上传），不利于真实使用与验收。需把 M3D 服务部署固化为一键脚本，并让历史上传可复用，再做端到端验收。

**代码修改**：
- `start_m3d_stack.sh`（新）— 一键启动 3D 验收栈：① M3D 服务（venv m3d，`CUDA_VISIBLE_DEVICES` 默认 GPU7，端口 8200，dtype float32）；② 轻量主后端（Med_display，`DEMO_SKIP_MODEL_STARTUP=1` 零显卡，端口 8000，`M3D_SERVICE_URL` 指向 8200）。幂等（已在跑则跳过，`FORCE=1` 强制重启）、tmux 会话 `med-3d` 双窗口、健康检查轮询、日志落 `runtime_logs/m3d/`。
- `g9v_med/src/MedSlideshow.jsx` — `Picker3D` 新增 `useEffect` 拉 `/volume/list`，把历史上传的 volume（含 vid）并入网格顶部供复用（去重、append-only、不默认选中）；修复 `withLabel` 会把上传 volume 的 `dataset_label`（'本地上传'）覆盖为 undefined 的问题（保留已有 label）。

**验证结果**：
- `start_m3d_stack.sh` 启动后 M3D `/health` ok、后端 `/volume/list` 200；首个 `/chat` 触发模型加载约 11s，之后 `loaded:true`（GPU7 占用约 15.5GB）。
- 经 5177 前端真实通路（vite proxy `/api`→8000）验收：`/api/volume/list` 返回历史 volume(`5bc866...`)、`/api/gallery/datasets` 4 个数据集 available、`/api/chat` 完整字段+`volume_vids` 返回 M3D SSE `token`+`[DONE]`、`/api/history` 正确回放 assistant(model=`M3D-LaMed-Phi-3-4B`)。
- `MedSlideshow.jsx` eslint clean，`npm run build` 通过。

**发现/结论**：
- 浏览器 MCP（cursor-ide-browser）当前不可用（available tools 为空），无法做纯视觉 UI 自动验收；已用前端真实网络通路 + 完整请求字段充分验证后端链路，纯视觉渲染（幻灯片/Picker 交互/气泡）需人工在 5177 点击确认。
- 中文 prompt（"请分析这份3D医学影像"）时 M3D 输出零散且偏英文（"scapula right ..."），英文 prompt 输出完整句子；印证"中文 prompt 包装/翻译"为必要优化项。

**备注**：M3D 服务需手动跑脚本启动（未纳入常驻守护）；多 volume 仍为顺序推理拼接。

---

## 2026-06-09 M3D adapter MVP：独立服务 + `/chat` 路由 + 前端 volume_vids 注入

**问题背景**：M3D 权重与第一层 volume 上传展示已就绪，需要继续完成「上传/选中的 3D volume → M3D-LaMed → 对话回答」的最小可用闭环，同时保持主后端 `Med_display` 环境不被 M3D 的 transformers/monai 依赖污染。

**代码修改**：
- `m3d_service.py`（新）— M3D 独立 FastAPI 推理服务，默认 `127.0.0.1:8200`，用 venv `/local_data/medical/envs/m3d` 启动；懒加载 `M3D-LaMed-Phi-3-4B`，提供 `GET /health` 与 `POST /m3d/infer`；内部调用 `volume3d.build_m3d_input(vid)` 生成 `(1,32,256,256)`，按 `<im_patch>`×256 + question → `model.generate(image_pt, input_ids)` 推理；用锁串行化单卡生成，避免并发抢显存。
- `serve_vllm.py` — 新增 `M3D_SERVICE_URL` / `M3D_SERVICE_TIMEOUT_SEC`，新增 `volume_vids` 表单字段；在 `/chat` 写入用户消息后、触发 vLLM 之前拦截 3D 请求：解析/校验 vid → 顺序调用 `m3d_service` → SSE 返回 token → 以 `model='M3D-LaMed-Phi-3-4B'` 落库；无 `volume_vids` 时原 vLLM/RAG 流程不变。
- `g9v_med/src/App.jsx` — `handleSend` 支持「只选 3D volume、不输入文字、不上传 2D 图」也可发送；从 `batch3d` 中提取上传 volume 的 `vid`，通过 `formData.append('volume_vids', JSON.stringify(...))` 注入 `/chat`；空 prompt 时默认文案为「请分析这份3D医学影像」。

**验证结果**：
- venv `/local_data/medical/envs/m3d` 依赖安装完成并 `pip check` 通过：`torch 2.3.1+cu121`、`transformers 4.42.4`、`monai 1.3.0`、`numpy 1.26.4`、`scipy 1.15.3`、`nibabel 5.4.2`、`accelerate 0.33.0`、`tokenizers 0.19.1`、`protobuf 7.35.0`。
- `m3d_selftest.py` 随机体数据自测通过，输出 `SELFTEST_OK`；真实上传 volume `5bc866c50d3d4e38` 自测通过，`volume3d_store/.../m3d_input.npy` 成功生成并返回文本。
- `m3d_service.py` 已用 `CUDA_VISIBLE_DEVICES=0` 启动，`GET /health` 正常；`POST /m3d/infer` 对 `5bc866c50d3d4e38` 返回结果。
- 重启 8000 后端（`DEMO_SKIP_MODEL_STARTUP=1 M3D_SERVICE_URL=http://127.0.0.1:8200`），`POST /chat` 携带 `volume_vids=["5bc866c50d3d4e38"]` 返回 SSE：`data: {"token": "..."} → [DONE]`，未触发 vLLM 加载；DB 落库两条消息，assistant 的 `model` 为 `M3D-LaMed-Phi-3-4B`。
- `serve_vllm.py`/`volume3d.py`/`m3d_service.py`/`m3d_selftest.py` `py_compile` 通过；`App.jsx` 无新增 lint；`npm run build` 通过（仅保留既有 Node 20.18.2 版本提示和 chunk size 警告）。

**后续**：
- 浏览器端在 5177 实际选择/上传 volume 后发送问题，验收 UI 侧交互、SSE 渲染与历史记录。
- 将 `m3d_service.py` 写入 tmux/启动脚本或 demo 部署脚本，避免手动启动。
- 优化中文用户问题与中文输出：M3D 原模型偏英文，可考虑 prompt 包装或后接现有中文模型翻译/总结。
- 多 volume 当前为顺序逐个推理后拼接，后续可限制单 volume 或设计多体对比模板。

---

## 2026-06-05 M3D 接入接力文档 + 加载/推理自测脚本

**问题背景**：M3D 权重已就绪，需把现状与后续步骤固化成「他人可直接接手」的文档，并提供一个开箱即用的加载/推理冒烟测试。

**代码修改**：
- `docs/M3D接入-接力文档.md`（新）— 完整接力文档：路线三层架构、已完成清单（volume3d/接口/前端/权重，含文件与行号）、M3D 技术规格（`<im_patch>`=32011、proj_out_num=256、`generate(images, inputs)` 约定、transformers 4.42 基线、monai 加载期硬依赖）、环境结论（不可用 Med_display 的原因 + GPU 0-3 空闲）、Step A~D 可执行命令、Photon 路线、端口/文件速查、坑清单。
- `m3d_selftest.py`（新）— 加载 + 图文前向 + 文本生成自测：随机体数据兜底或传 vid 走 `volume3d.build_m3d_input`，照抄 M3D 调用约定，通过打印 `SELFTEST_OK`。

**验证结果**：文档/脚本为离线产物，不影响运行中的 8000/5177；脚本待 venv m3d 装依赖后执行（见接力文档 Step A/B）。

---

## 2026-06-05 M3D-LaMed-Phi-3-4B 权重下载完成 + 完整性校验通过

**问题背景**：M3D adapter 第一步是把权重落到服务器。此前 `snapshot_download`（hf-mirror）反复卡 0%/极慢，`hf_transfer` 无效，故改用 `dl_m3d.sh`（curl 串行断点续传，走 Clash 代理直连 huggingface.co，按文件名只取 safetensors 套 + 必要小文件，排除 16GB 重复的 fp32 `model.bin`）。本条记录下载收尾与校验。

**代码修改**：
- 无源码改动；仅落盘权重到 `/local_data/medical/models/M3D-LaMed-Phi-3-4B/`。

**验证结果**：
- `dl_m3d.sh` 输出 `M3D_CURL_DONE`，4 个分片齐全：`model-0000{1..4}-of-00004.safetensors` = 4.96+4.98+4.99+1.26 = **16.19GB**，与 `model.safetensors.index.json` 声明的 `total_size 16.2GB` 一致。
- 逐分片读 safetensors header 成功（张量数 62/66/83/406），无截断/损坏。
- 配套文件齐：`mm_projector.bin`(220MB)、`tokenizer.model`(499KB)、`config.json`、`configuration_m3d_lamed.py`、`modeling_m3d_lamed.py`、`generation_config.json`、`special_tokens_map.json`、`tokenizer_config.json`、`added_tokens.json`、`README.md`。
- 服务侧无影响：`/volume/list` 200、5177 前端 200 正常。

**下一步**：加载自测。优先用 `Med_display` 试 `from_pretrained(trust_remote_code=True)`；若因 `transformers` 版本（M3D 自定义代码依赖 `Phi3Model` 旧接口 + monai）报错，转用 venv `/local_data/medical/envs/m3d`(py3.10) 装 M3D requirements 重试。**绝不改动 Med_display 现有依赖**。

---

## 2026-06-05 第一层：3D volume 真实上传 + 预处理 + 展示（模型无关）

**问题背景**：确定路线——① 统一 volume 上传展示，② 接 M3D adapter，③ 同套流程接 Photon。本条落地第一层：让用户真实上传 3D 体数据（不再只从内置数据集挑），后端解析为切片预览，前端复用幻灯片展示。M3D 权重下载与 adapter 另行推进。

**代码修改**：
- `volume3d.py`（新）— 模型无关的体数据层：`ingest_volume`（.nii/.nii.gz/.npy → 落盘 `volume3d_store/<vid>/`：原始文件 + meta.json + 预览切片 PNG）；nifti 解析转 (D,H,W) 并读取 spacing；鲁棒 min-max 归一化（0.5%/99.5% 分位裁剪）；`build_m3d_input` 生成 (1,32,256,256) float32 0-1 缓存（scipy zoom 重采样，回退最近邻）；`slice_path`/`get_meta`/`list_volumes`。依赖 numpy/nibabel/scipy/PIL（Med_display 已具备）。
- `serve_vllm.py` — `import volume3d`；新增 `POST /volume/upload`、`GET /volume/list`、`GET /volume/{vid}`、`GET /volume/{vid}/slice/{index}`（FileResponse PNG）。
- `g9v_med/src/MedSlideshow.jsx` — 新增统一 `sliceUrl()`（含 vid 走 `/volume/{vid}/slice`，否则走 `/gallery/slice`）；`VolumeCube`/`SliceFrame`/`buildSliceItems` 改用之；`Picker3D` 新增「⬆ 上传本地 3D」按钮（`.nii/.nii.gz/.npy`，多选）→ `POST /volume/upload` → 上传项置顶并入网格(带「本地」标记)并自动选中；`keyOf` 统一 gallery/upload 选择键，框选逻辑兼容。
- `g9v_med/src/Gallery3D.jsx` — `SliceViewer` 支持 `card.vid`：切片 URL 与预加载走 `/volume/{vid}/slice`，上传 volume 不拉取数据集报告（detail 用本地占位初值）。

**验证结果**：`volume3d.py` 自测通过（npy/nifti 解析、预览切片、(1,32,256,256) 输入、spacing/轴向转换正确）；`py_compile` 通过；前端 eslint clean、`npm run build` 通过。重启后端(8000, DEMO_SKIP_MODEL_STARTUP=1) 端到端实测：nifti 上传成功(50 层)、`/volume/{vid}` 200、切片图真实 PNG、越界/不存在 404、`/volume/list` 正确。

**备注**：M3D-LaMed-Phi-3-4B 权重经 curl 走 Clash 代理(美/日 IEPL ~0.8MB/s)后台续传中（仅 safetensors 套 ~16GB，排除 16GB fp32 model.bin）。环境：venv `/local_data/medical/envs/m3d`(py3.10) 已建待装依赖；下完后优先用 `Med_display` 试加载（注：M3D 自定义代码依赖 `transformers.Phi3Model` + monai，与 transformers 5.3 可能不兼容，不行再用独立 venv，绝不动现有环境）。

---

## 2026-06-04 选择器框选取消 + 3D 原生模型调研（M3D / Photon）

**问题背景**：用户反馈 3D 影像选择器已经支持拖方框批量选择，但不能拖框批量取消；同时准备讨论真实上传管线，要求先调研 M3D 与 Photon，不立即实现。

**代码修改**：
- `g9v_med/src/MedSlideshow.jsx` — `Picker3D` 新增框选模式：从已选卡片上按下并拖框时进入 `remove` 模式，框和卡片红色预览，松手后批量删除框内已选项；从空白/未选项拖框仍为批量加入。选择器提示文案同步说明“空白/未选项拖框加入、已选项拖框取消”。

**调研结论**：
- M3D（BAAI-DCAI/M3D）输入规范为 `.npy`，shape 需处理到 `1*32*256*256`，归一化到 0-1；M3D-LaMed 支持 3D 图文检索、报告生成、VQA、定位、分割等任务。
- Photon（alibaba-damo-academy/Photon）是原生 3D volume MLLM，输入为 `.nii.gz`，官方预处理为 RAI 重定向、spacing `(1,1,1)`、center crop/pad 到 `(364,364,364)`、HU 裁剪 `[-1000,1000]`；采用 instruction-conditioned token scheduling + surrogate gradient propagation 做可变长度 token 压缩，强调不靠简单 2D slice sampling。
- 本机 `Med_display` 环境已有 `nibabel`、`numpy`、`torch`、`transformers`，缺 `SimpleITK`、`pydicom`、`monai`；本地模型注册表未发现 M3D/Photon 权重。

**验证结果**：`MedSlideshow.jsx` eslint clean，`npm run build` 通过，5177 HMR 已热更新。

---

## 2026-06-04 3D 影像输入接口改为「体↔切片」双层（立方体堆叠 + 切片展开）

**问题背景**：用户指出此前把每个 volume 平铺成一张卡不符合临床实际——用户真正输入的是「一个 3D volume = 一摞切片」，单 volume 时应把它的切片展开滑动浏览；多 volume 时才需要并列，且应一眼能看出每个是「由多片组成的 3D 体」（立方体被切成一片片的侧视）。

**代码修改**：
- `g9v_med/src/MedSlideshow.jsx` 重构为双层：
  - 抽出底层 `Coverflow`（轨道/吸附 scroll-snap/滚轮整张翻页/方向键/按距中心缩放-倾斜-重叠变换/`initialIndex` 居中），由 `renderCard` 决定卡片内容、`cardWidth/Height` 参数化。
  - 新增 `VolumeCube`（L2 体层卡）：取该 volume ~6 张等间隔切片，CSS 沿斜后方向堆叠（封面最清晰、后排错位露边 + 亮度递减 + 透视），呈现「长方体切成多片」；悬停整摞拉开 + 封面 cine 播放。
  - 新增 `SliceFrame`（L1 切片层卡）：单层切片图 + 「第 i/N 层」。
  - `Slideshow3D` 改双层状态机：`volumes.length<=1` 直接 single（切片展开，初始居中到中间层，无返回）；多 volume 默认 multi（立方体幻灯片），点卡片 → `setMode('single')` 钻入该体切片层，顶部出现「← 全部影像」。层数>60 时 single 等间隔采样代表层（精确逐层在放大里）。`Picker3D` 保留（框选+单击）。
- `g9v_med/src/Gallery3D.jsx` — `SliceViewer` 初始层支持 `card.startIndex`（从指定层打开）。
- `g9v_med/src/App.jsx` — `Slideshow3D` 的 `onOpen` 改为 `onOpenSlice(vol, sliceIndex)`，钻取打开 `SliceViewer` 并 `startIndex` 定位到点击层。

**验证结果**：`MedSlideshow.jsx`/`Gallery3D.jsx` eslint clean（App.jsx 仅历史基线告警，本次仅改一行 `onOpenSlice` 未新增）；`npm run build` 通过；5177 HMR 热更新。

---

## 2026-06-04 幻灯片卡片悬停 cine 预览

**问题背景**：用户确认要「悬停哪张哪张播放切片」（hover-only cine），其余保持静态。

**代码修改**：
- `g9v_med/src/MedSlideshow.jsx` — `SlideCard` 新增 `hover`/`idx` 状态：鼠标悬停时 `setInterval`(110ms) 稀疏采样(≤24 帧)循环播放该卡切片，左下角角标同步显示「当前层/总层」；移开恢复中间代表层（复位放 `onMouseLeave`，effect 仅管 interval，避免 set-state-in-effect 告警）。

**验证结果**：eslint clean、`npm run build` 通过、5177 HMR 热更新。

---

## 2026-06-04 3D 影像输入接口交互调整（框选 / 滚轮翻片修复 / 多片切片堆叠）

**问题背景**：用户试用第一版后提三点：① 选择器只能一张张点，要支持「拖方框批量框选」；② 鼠标悬停幻灯片时滚轮上下滚动卡片不动、只能拖底部滚动条；③ 同屏最多约 3 张（中间+两侧各一），希望显示 5~7 张「切片堆叠」效果（立方体切成一片片的 3D→2D 感）。真实上传管线暂不做。

**代码修改**（均在 `g9v_med/src/MedSlideshow.jsx`）：
- **滚轮翻片修复**：根因是 `scroll-snap-type: x mandatory` 会把滚轮造成的小幅 `scrollLeft` 吸附回原位 → 视觉不动。改为滚轮上下 = 翻一张切片：算出当前最居中卡 index，`scrollTo({behavior:'smooth'})` 切到相邻卡并居中（带 180ms 节流），由 mandatory snap 精确定心；另加左右方向键翻片。
- **多片切片堆叠（coverflow）**：卡宽 420→188、间距 28→10，同屏可见从 ~3 张增至 ~5~7 张；`applyTransforms` 改为按「距中心第几张」梯度：`scale 1→每远一张 -0.16`、`opacity 1→-0.18`、`rotateY ±(≤2.2)*16°`、向中心 `translateX` 轻微重叠、`z-index`/阴影随距离衰减；track 加 `perspective:1400px` 形成 3D 切片堆叠。
- **框选批量选择**：`Picker3D` 网格新增拖拽矩形框选——`onMouseDown` 记起点，移动 >6px 进入框选并实时画框 + 高亮框内项（视口坐标 `getBoundingClientRect` 求交），松手把框内全部并入已选；未拖动则当作单击切换。框选期 `body.userSelect=none`、item 子元素 `pointerEvents:none` 保证命中卡片容器；新增框选矩形与「框内未选」高亮样式。

**验证结果**：`MedSlideshow.jsx` eslint clean，`npm run build` 通过；5177 dev server HMR 已热更新该文件。交互手感待用户浏览器实测反馈。

---

## 2026-06-04 聊天内「3D 影像输入接口」第一版（顶部吸附幻灯片 + 选择器）

**问题背景**：上一条做的是独立的 3D 数据集画廊（`?view=gallery3d`），但用户真实意图是把 3D 影像做成**对话的输入接口**：用户传入一批 3D 影像 → 在聊天窗口顶部用幻灯片展示这一批 → 基于它们提问。幻灯片有明确视觉/交互要求：横向滚动卡片、居中吸附(snap)、居中卡 100%/两侧 ~75% 并降低透明度、随离中心距离平滑渐变缩放、轻微阴影层级感、滚轮上下=左右滚动。要求在 5177（RAG 入口）上做，保留 `?view=gallery3d` 画廊不动。当前聊天上传仅支持 2D 位图（`<Upload>` 无 accept 限制但只对 jpg/png 等有效），3D 格式（nii/nii.gz/dcm/npy）浏览器无法渲染、模型也吃 2D 帧，真实上传需后端切片化（后置）。

**代码修改**：
- `g9v_med/src/MedSlideshow.jsx`（新）— `Slideshow3D`：聊天顶部幻灯片，CSS `scroll-snap-type: x mandatory` + `scroll-snap-align: center` 实现松手吸附；`scroll` 事件 rAF 内按每张卡中心与轨道中心距离计算 `scale(1→0.75)`/`opacity(1→0.55)`/阴影/`z-index`，配 `transition` 平滑；滚轮竖向转横向 `scrollLeft`；两侧 padding=`calc(50% - 卡宽/2)` 让首尾卡也能居中。`Picker3D`：从 `/gallery/*` 选若干病例组「本轮批次」（第一版替代真实上传）。`SlideCard` 支持移出/点击放大。
- `g9v_med/src/Gallery3D.jsx` — `SliceViewer` 改为 `export`（聊天侧点击幻灯片卡片复用切片浏览器）。
- `g9v_med/src/App.jsx` — 引入 `Slideshow3D`/`Picker3D`/`SliceViewer`；新增 `batch3d`/`show3dPicker`/`viewer3dCase` 状态；`Content` 顶部在 `ENABLE_RAG_DEMO && batch3d.length>0` 时渲染 `Slideshow3D`；输入区工具栏新增「3D 影像」按钮（仅 5177）打开选择器；挂载 `Picker3D` 与 `SliceViewer` 覆盖层。

**验证结果**：`Gallery3D.jsx`/`MedSlideshow.jsx` eslint clean，`App.jsx` 无新增 lint；`npm run build` 通过。起后端 8000(`DEMO_SKIP_MODEL_STARTUP=1`)+前端 5177(`dev:rag`)，5177 经 `/api` 代理访问 `/gallery/datasets` 200。

**备注**：第一版「批次」来源是内置数据集选择器（替代真实上传），尚未把批次注入 `handleSend` 发给模型；真实「上传 .nii.gz/DICOM/.npy → 后端切片」管线与「批次→模型提问」为下一步，需确认上传格式与后端是否装 `nibabel/pydicom`。

---

## 2026-06-04 3D 医学影像展示画廊（横向卡片轮播 + 切片浏览器）

**问题背景**：用户希望在前端新增一个 3D 医学影像展示界面，把 `/slow_share/yanchangdong/datasets/medical` 下的 3D CT 数据集（3DRad、AMOS-MM、M3D-Cap、M3D-Test）以「类似 iPhone 后台多任务的左右滑动卡片」方式展示：鼠标滚轮上下滑动 = 卡片横向滚动，单击卡片放大并可逐层查看切片。这些数据集本质都是「一个病例 = 一叠按 Z 轴深度排列的 2D 切片图」（3DRad/AMOS 切片直接在病例目录，M3D 在 `Axial_*` 子目录下，且 M3D 切片名 `0.png/10.png` 非零填充需自然排序）。

**代码修改**：
- `gallery3d.py`（新）— 纯文件逻辑模块（不依赖模型/GPU）：数据集注册表 `DATASETS`（rad3d_crop/amos/m3d_cap/m3d_test，含 layout=flat/axial、扩展名、是否带 text.txt 报告）；切片自然排序 `_natural_key`；axial 布局自动取 `Axial_*` 子目录；`list_datasets/list_case_cards/case_detail/list_slices/slice_path`；含路径逃逸（`relative_to(DATA_ROOT)`）与越界校验。数据根可用环境变量 `GALLERY3D_DATA_ROOT` 覆盖。
- `serve_vllm.py` — `import gallery3d`；文件末尾新增 4 个接口：`GET /gallery/datasets`、`GET /gallery/cases`（分页采样卡片）、`GET /gallery/case/{ds}/{id}`（详情+报告文本）、`GET /gallery/slice/{ds}/{id}/{index}`（FileResponse 按深度返回切片图，带 1 天缓存头）。
- `g9v_med/src/Gallery3D.jsx`（新）— 全屏画廊组件：横向卡片轮播 + 滚轮竖向转横向滚动 + 滚动到右端自动加载更多；卡片鼠标悬停循环播放切片（cine 预览，最多稀疏采样 24 帧）；顶部数据集筛选标签；单击卡片弹出切片浏览器（大图 + 滑块/滚轮/方向键逐层浏览 + 相邻切片预加载 + 病例报告文本侧栏，Esc 关闭）。
- `g9v_med/src/App.jsx` — 引入 `Gallery3D`；新增 `showGallery3D` 状态；支持深链 `?view=gallery3d`；侧栏「新对话」下方新增「3D 影像画廊」入口按钮（紫色渐变，`styles.gallery3dBtn`）；渲染分支挂载画廊。

**验证结果**：`py_compile gallery3d.py serve_vllm.py` 通过；`gallery3d` 自测覆盖 4 个数据集卡片采样/切片自然排序（slice_000→031、0.png→194.png）/越界/路径逃逸全部正确；`npm run build` 通过，`Gallery3D.jsx` eslint clean（无 set-state-in-effect 告警）。起测试后端（`DEMO_SKIP_MODEL_STARTUP=1`，零显卡占用）端到端实测：`/gallery/datasets` 返回 4 个 available 数据集（3039/400/2000/2000 例）；4 数据集缩略图均 HTTP 200（jpg/png 真实 512×512 字节）；越界切片/未知数据集/不存在病例均正确 404。前端 5173 经 vite `/api` 代理访问后端 8000 `/gallery/*` 链路 200 打通。

**备注**：当前为纯展示画廊，模型联动（把某病例发给模型做诊断/问答）后置。3DRad 原始 `.npy` 体数据需后端转图，暂未纳入。浏览器可视化验收待在 Cursor 内激活浏览器标签后补做。

---

## 2026-06-03 表格电子化原图放大预览

**问题背景**：用户试用表格电子化后，希望点击原始表格图片可放大显示，便于直接对照 OCR 解析后的电子表格内容是否正确。

**代码修改**：
- `g9v_med/src/TableDigitizer.jsx` — 新增 `previewImage` 状态与 `openImagePreview()`；上传前预览图、左侧历史缩略图、右侧编辑器原图缩略图均支持点击放大；新增遮罩式大图预览面板、关闭按钮与提示文案，点击遮罩可返回编辑。

**验证结果**：`npm run build` 通过。当前 5177 前端、8000 后端、8100 vLLM 均保持监听；`G9-V-Med-0417-49000` `vllm_ready=true`。

---

## 2026-06-02 RAG 多语料库选择 + 后端「跳过模型加载」启动开关

**问题背景**：RAG 此前硬编码只支持 `war_trauma` 单语料库。用户要求前端可点选语料库（为后续新增语料库预留入口）。另外，为在显卡被占满时也能起前端看 UI / 调接口，需要后端能跳过 startup 的默认模型加载（否则 startup 会 adopt/拉起 vLLM 抢显卡）。

**代码修改**：
- `serve_vllm.py` — 新增语料库注册表 `RAG_CORPUS_REGISTRY`（id/label/description/ready/default_top_k）+ `RAG_CORPUS_INDEX` + `get_rag_retriever(corpus_id)`（按 id 取检索器，未知/未就绪抛 400）；新增 `GET /rag/corpora`（返回语料库列表，war_trauma 附带 corpus/embedding 存在性）；`/chat` 与 `/rag/retrieve` 的语料库校验从硬编码 `!= "war_trauma"` 改为走 `get_rag_retriever`，返回的 `corpus` 字段也改为动态值；`startup` 钩子新增 `DEMO_SKIP_MODEL_STARTUP` 开关，置 `1/true/yes` 时跳过默认模型加载（UI/接口可用、零显卡占用）。当前注册 `war_trauma`(ready) 与占位 `general_med`(ready=false，建设中)。
- `g9v_med/src/App.jsx` — 新增 `ragCorpus`/`ragCorpora` 状态、`fetchRagCorpora()`（失败回退到内置 fallback 列表）；初始化时拉取 `/rag/corpora`；RAG 开关区文案改为「使用知识库检索 (RAG)」，勾选后展示语料库下拉（未就绪项 `disabled` 并标注「建设中」，切换时同步该语料库 `default_top_k`）；`handleSend` 的 `rag_corpus` 由写死 `'war_trauma'` 改为 `ragCorpus`。

**验证结果**：`py_compile serve_vllm.py table_ocr.py` 通过；`npm run build` 通过（App.jsx 既有基线 lint 未受影响，新增代码无新错误）。`DEMO_SKIP_MODEL_STARTUP=1` 起后端 curl 实测：`/rag/corpora` 返回 `war_trauma`(ready，corpus/embedding 存在=true)+`general_med`(建设中)；`/task-modes` 含 `table_digitize`；`/vllm/status` `current_model=null`（未抢显卡）。浏览器实测 5177：勾选 RAG 后语料库下拉正常（战创伤教材可选 / 通用医学知识库 disabled），点「表格电子化」Tab 进入上传识别工作台。

**备注**：前端演示地址 `http://10.31.112.13:5177/`（`npm run dev:rag`）。后端 8000 以 `DEMO_SKIP_MODEL_STARTUP=1` 运行，仅供 UI/接口浏览；真正聊天/OCR 需另起多模态模型。后续新增语料库只需在 `RAG_CORPUS_REGISTRY` 注册并在 `get_rag_retriever` 接入检索器，前端无需改动。

---

## 2026-06-02 表格电子化（OCR）模块（先用当前多模态模型）

**问题背景**：用户启动前端重构，计划新增两个功能（表格电子化、RAG 多语料库选择）。本轮先落地「表格电子化」：用户选该模式后上传表格图片，OCR 识别为可编辑电子表格。按用户要求先用当前在线的多模态模型做 OCR（后续再评估专用 OCR 模型）。

**代码修改**：
- `table_ocr.py`（新）— 纯逻辑模块：OCR 提示词、把模型输出解析为标准 `{title,columns,rows}`（兼容 JSON/Markdown/HTML，含兜底）、列对齐、CSV 导出。无第三方依赖，可独立 py_compile/单测。
- `serve_vllm.py` — import `Body`/`table_ocr`；`init_db` 新增 `table_docs` 表；任务模式注册表 `TASK_MODE_META` 新增 `table_digitize`（kind=table）；新增端点 `/table/ocr`（调当前模型识别并落库）、`/table/docs`、`/table/{id}` GET/PUT/DELETE、`/table/{id}/export.csv`。模型不在线时 `/table/ocr` 返回 503 明确提示。
- `g9v_med/src/TableDigitizer.jsx`（新）— 表格电子化工作台：上传图→识别→可编辑表格（增删行列、改表头/单元格）、保存、导出 CSV、历史列表、原图缩略图、识别质量告警与原始输出查看。
- `g9v_med/src/App.jsx` — 引入 `TableDigitizer`；新增 `showTableWorkspace`/`tableInitialDocId` 状态；支持深链 `?view=sheets[&doc=xxx]`；fallback 任务模式与后端一致新增 `table_digitize`；任务 Tab 点击「表格电子化」分流到独立工作台；渲染分支挂载工作台。

**验证结果**：`py_compile serve_vllm.py table_ocr.py` 通过；`table_ocr` 解析自测覆盖 JSON/Markdown（缺列补齐）/HTML/兜底/CSV 全部正确；`npm run build` 通过；`TableDigitizer.jsx` eslint clean（`App.jsx` 既有 35 个 unused-vars 与 1 个 set-state-in-effect 属历史基线，本轮未处理）。

**备注**：当前 8 张 A800 被外部 `cardio_qwen3_5`（3D-MLLM）8 卡全参训练占满（11:23 起约 5h），无在线多模态模型，OCR 端到端联调（识别真实表格、评估质量）待显卡空闲后进行；前后端链路已就绪。用户确认：在本地 `g9v_med`（remote=medical-visual）原地重构、不动该训练。

---

## 2026-05-20 5173 隐藏深度搜索 + 5177/embedding 全套起 RAG

**问题背景**：上一轮把「深度搜索」Tab 直接显示在 5173 普通入口，但 5173 没有设 `VITE_ENABLE_RAG_DEMO=true`，前端 `ragEnabled = ENABLE_RAG_DEMO && enableRag` 永远为 false——后端不会真做检索，但 system prompt 已经追加了「本轮可能附带外部检索得到的文献/教材片段」之类的提示，会让模型编造 `[1][2]` 引用，属于误导性体验。同时用户希望深度搜索能真的检索教材，所以要把 RAG 全套（5177 前端 + Qwen3-VL embedding 服务）起来。

**代码修改**：
- `g9v_med/src/App.jsx` — 新增 `filterAvailableTaskModes`，当 `ENABLE_RAG_DEMO=false`（即 5173 普通入口）时过滤掉 `id === 'deep_search'` 的任务模式；`fetchTaskModes` 拿到后端返回或 fallback 列表后统一过此过滤。5173 自此只显示「健康问答 / 报告解读 / 药盒识别」三个 Tab，5177 显示全部四个。

**运维变更**：
- 在 `med-display-backend` tmux 新建窗口 `emb-65507`：
  ```
  CUDA_VISIBLE_DEVICES=7 /root/miniconda3/envs/med-rag/bin/python \
    -m vllm.entrypoints.openai.api_server \
    --served-model-name qwen3-vl-embedding \
    --model Qwen/Qwen3-VL-Embedding-2B \
    --trust-remote-code --host 127.0.0.1 --port 65507 \
    --runner pooling --gpu-memory-utilization 0.3 --max-model-len 8192
  ```
  首次启动报 KV cache 不够（默认 max_seq_len=262144 需要 28GB KV，0.3 显存比下只够 18GB），加 `--max-model-len 8192` 后正常起来。模型 2B、占用约 4.3 GiB。
- 新建窗口 `frontend-5177`：`cd g9v_med && npm run dev:rag`（脚本里设 `VITE_ENABLE_RAG_DEMO=true vite --host 0.0.0.0 --port 5177`），5177 端口启动成功，HMR 加载完毕。

**验证结果**：
- `curl /v1/models @65507` 返回 `qwen3-vl-embedding`，`max_model_len=8192`。
- `curl /rag/status @8000` 返回 `embedding_service_ok=true`、`corpus_exists=true`、`embedding_exists=true`。
- `curl -F prompt='战创伤休克的初步处理原则' /rag/retrieve` 返回 3 个高分 chunk（score 0.86/0.86/0.85），来源分别是第一卷《战创伤救治卫勤组织与实施》、第11卷《战创伤护理与心理》、第5卷《耳鼻咽喉头颈部战创伤救治》。
- 端到端 `/chat task_mode=deep_search enable_rag=true rag_top_k=3`：前缀 `data: {"rag_sources": [...]}` 携带 3 段检索证据，模型严格按教材片段生成「初步判断 / 可见证据 / ...」卡片回答；DB 中 `task_mode='deep_search'`、`enable_rag=1` 落库。
- 5173 浏览器侧（同源代理）刷新后任务 Tab 只剩 3 个，深度搜索消失；5177 入口任务 Tab 显示全部 4 个，深度搜索带 RAG 紫色徽标，切换到该 Tab 时联动勾选 RAG 开关。

**附带影响**：
- GPU 7 新增 4.3 GiB 占用（Qwen3-VL-Embedding-2B 常驻）；总 GPU 占用：GPU 4/5 ≈ 35 GiB 各（0516-13000 主模型），GPU 7 ≈ 4.3 GiB（embedding）。
- 5176（蚂蚁阿福对照页）与本次改动无关，仍按需 `npm run dev:antafu` 单独启动。

---

## 2026-05-20 默认证据化卡片 SP + 任务模式 Tab + 卡片标题渲染

**问题背景**：
1. 用户希望「九格多模态医学助手 / 证据化卡片」prompt 作为默认 system prompt，但当前代码 `SYSTEM_PROMPT` 仍是旧版「资深医学影像专家」，且前端 `useSystemPrompt` 默认 `false`，导致用户不勾选 SP 时模型完全裸跑、问"你是谁"也答不出系统身份；用户编辑过的 SP 只是内存级覆盖，重启会丢。
2. 用户希望参考蚂蚁阿福分「深度搜索/健康问答/报告解读/药盒识别」四类任务设置不同 prompt。
3. 模型已能正确输出 `【初步判断】` `【可见证据】` 等卡片格式（见 session `a7c52deb`），但前端把 `【XXX】` 当成普通段落渲染，没有加粗、没有视觉分块，章节连成一坨。

**代码修改**：
- `serve_vllm.py`
  - 替换 `SYSTEM_PROMPT` 为用户提供的「九格多模态医学助手 / 证据化卡片」完整版（含身份声明、总体原则、9 类卡片定义、卡片选择规则、输出格式与思考语言策略）。
  - 新增 `TASK_MODE_PROMPTS`（`general` / `report` / `drug` / `deep_search` 四套追加 prompt）与 `_compose_system_prompt`，按 `task_mode` 拼接到主 SP 后。
  - `_build_messages` 接受 `task_mode` 参数；`/chat` 端点新增 `task_mode: str = Form("general")`，调用 `_build_messages` 与两处持久化 INSERT 均带上 `task_mode`。
  - `migrate_db` 新增 `task_mode TEXT` 列；`/history/{session_id}` 返回 `task_mode`。
  - 新增 `GET /task-modes` 端点，输出 `id/label/description/default_enable_rag/addon_prompt`，供前端渲染顶部 Tab。
- `g9v_med/src/App.jsx`
  - `useSystemPrompt` 默认改为 `true`（默认启用证据化卡片 SP）。
  - 新增 `taskModes` / `taskMode` 状态与 `fetchTaskModes()`；提供前端 fallback 四项；切换 Tab 时若 mode 默认 RAG 且 `ENABLE_RAG_DEMO=true` 则同步联动 RAG 开关。
  - 输入框上方新增任务 Tab UI（`taskTabsBar` / `taskTab` / `taskTabActive` / `taskTabDot`），紫色高亮选中态，`deep_search` 在 5177 RAG 入口下显示 `RAG` 徽标。
  - TextArea placeholder 跟随 `taskMode` 切换。
  - `formData` 新增 `task_mode`；`aiMsgInit` 也带上 `task_mode`，便于流式期间立即在元信息栏显示标签。
  - 新增 `formatCardHeaders`：把整行 `【XXX】` 转成 Markdown h3；ReactMarkdown 的 `h3` 组件识别 `【...】` 文本时渲染为「左侧紫色色条 + 浅紫渐变背景 + 圆角」的视觉卡片头，普通 h3 保留原样式。主回答与翻译两条渲染 pipeline 都接入了 `formatCardHeaders`。
  - assistant 元信息栏新增任务模式徽章（从 `taskModes` 取 label，浅紫底）。
- 运维：`kill 17557`（旧 daemon 后端）→ 在 `med-display-backend:1` 重启 `VLLM_GPUS=4,5 DEMO_DEFAULT_MODEL=0516-13000 python3 serve_vllm.py`。

**验证结果**：
- `python3 -m py_compile serve_vllm.py` 通过；`App.jsx` 无 lint。
- `npm run build` 通过（Node 20.18.2 与 chunk 偏大 warning 与之前一致，未阻断）。
- `curl /task-modes` 返回完整四项；`curl /system-prompt` 返回新 SP 头部包含"九格多模态医学助手系统，是由启元实验室研制"。
- 端到端 `/chat` 跑 `task_mode=report`，模型按 `【初步判断】/【可见证据】/【推理依据】/【需要追问的信息】` 流式输出；DB 中 `task_mode='report'`、`use_system_prompt=1` 落库正确。
- 旧 vLLM `_adopt_existing` 未成功（12 次 health check 失败后由 `vllm_manager.start()` 重启 0516-13000，约 111s 加载完成），属正常路径，无数据损失。

**附带影响**：
- 默认行为变化：用户不再需要手动勾选 SP，所有新对话都会自动注入证据化卡片 prompt；旧会话不受影响（DB 中 `use_system_prompt`/`task_mode` 字段保留历史值）。
- 任务 Tab 不会影响 RAG 已有逻辑：`deep_search` 模式仅在 5177 入口（`VITE_ENABLE_RAG_DEMO=true`）下显示并联动开关，5173 普通入口下行为与之前一致，只是会自动勾选 SP。

---

## 2026-05-20 新增 0516-13000 模型并改前端模型过滤与同源代理

**问题背景**：
1. 用户希望在 demo 中接入新训练的 `0516-13000` 检查点（基于 Qwen3.5-9B 基座，权重位于 `/local_data/work/models/0516-13000`）。
2. 实际部署时发现两个长期问题导致用户投诉「历史记录没了 / 模型只剩两个」：
   - 前端默认 `API_BASE = http://${hostname}:8000`，在远程浏览器或端口转发场景下会请求一个浏览器侧无法直连的 `localhost:8000`，导致 `/sessions`、`/models` 全部失败，回退到只有 2 项的 fallback 列表。
   - 前端 `App.jsx` 中存在硬编码 `DEMO_ONLY_MODELS = ['Qwen3.5-9B', 'G9-V-Med-0417-49000']`，会把后端返回的 `/models` 强制过滤成两个，新加的模型即使后端注册成功也不会显示。

**代码修改**：
- `serve_vllm.py` — 在 `VLLM_MODEL_SPECS` 与 `MODELS` 中各新增一项 `"0516-13000"`，使用默认 2 卡 / `tensor_parallel_size=2` / `max_model_len=32768` / `gpu_memory_utilization=0.40` / `reasoning_parser="qwen3"` / `recommended_max_tokens=4096`，路径指向 `/local_data/work/models/0516-13000`。
- `g9v_med/src/App.jsx` — 默认 `API_BASE` 由 `http://${hostname}:8000` 改为同源 `/api`；移除 `DEMO_ONLY_MODELS` 常量与 `models.filter(...)` 过滤；fallback 列表追加 `0516-13000`。
- `g9v_med/vite.config.js` — 新增 `server.proxy['/api']`，把前端 `/api/*` 反代到 `http://127.0.0.1:8000/*`，浏览器只需访问 5173 即可同时拿到后端接口。

**验证结果**：
- `python -m py_compile serve_vllm.py` 通过；`App.jsx` 与 `vite.config.js` 无 ReadLints 报错。
- `curl http://127.0.0.1:5173/api/models` 返回 8 个模型，包含 `0516-13000`；`curl http://127.0.0.1:5173/api/sessions` 返回 81 条历史。
- `curl http://127.0.0.1:5173/api/vllm/status` 显示 `"current_model": "0516-13000"`，`vllm_ready=true`，`error=""`。
- GPU 4/5 各占用约 35 GiB，2 卡 TP=2 推理正常。
- 浏览器侧通过 `http://localhost:5173` 即可看到完整模型列表与历史。

**附带产物**：
- 新增 `.cursor/skills/g9v-med-demo-ops/SKILL.md`，记录 5173/8000 启停、tmux 选择（`med-display-backend` / `med-demo`）、`deploy_demo.sh` 推荐流程、新增 vLLM 模型的两处编辑位置、常见 GPU 残留 worker 排查，作为下次重启或加模型时的参考。

---

## 2026-05-08 新增 5177 战创伤 RAG 实验入口

**问题背景**：需要把战创伤 RAG 作为可选开关接入 G9-V-Med-Demo，同时保留 5173 原版界面不动，避免实验功能影响当前稳定演示。

**代码修改**：
- `war_trauma_rag.py` — 新增轻量检索模块，加载战创伤教材 chunks 和 embedding 矩阵，调用 Qwen3-VL embedding 服务并返回 top-k 来源。
- `serve_vllm.py` — `/chat` 新增默认关闭的 `enable_rag`、`rag_top_k`、`rag_corpus` 字段；开启 RAG 时只增强本轮模型输入，不改写用户原始历史；新增 `/rag/status` 和 `/rag/retrieve`。
- `g9v_med/src/App.jsx` — 新增仅由 `VITE_ENABLE_RAG_DEMO=true` 启用的战创伤 RAG 开关、Top K 输入、SSE 来源解析和检索来源展示。
- `g9v_med/package.json` — 新增 `npm run dev:rag`，固定启动 5177 RAG 实验前端；`npm run dev` 继续用于 5173 原版。
- `requirements.txt`、`README.md`、`.cursor/skills/g9v-med-demo-guide/api-reference.md` — 补充 RAG 依赖、入口和接口说明。

**验证结果**：`/root/miniconda3/envs/Med_display/bin/python3 -m py_compile serve_vllm.py war_trauma_rag.py` 通过；`npm run build` 通过。构建仍提示 Node.js 20.18.2 低于 Vite 建议版本、bundle chunk 偏大，未阻断。

---

## 2026-05-06 分离九格原版与阿福对照版端口

**问题背景**：阿福对照页需要作为独立演示版本运行在新端口（如 5176），不能影响 5173 上原来的九格单独模型前端；5173 页面不应出现“打开阿福对照页”入口。

**代码修改**：
- `g9v_med/src/App.jsx` — 新增 `VITE_ENABLE_ANTAFU_COMPARE=true` 开关；默认关闭阿福对照入口和 `/antafu` 对照页，保持原九格页面行为
- `g9v_med/src/App.jsx` — 仅在启用 `VITE_ENABLE_ANTAFU_COMPARE` 时显示“打开阿福对照页”入口并允许 `/antafu` / `?view=antafu` 进入左右分屏
- `g9v_med/package.json` — 新增 `npm run dev:antafu`，固定以 `VITE_ENABLE_ANTAFU_COMPARE=true` 启动 5176 端口

**验证结果**：`npm run build` 通过；`App.jsx` 无 IDE linter 报错；已保留 5173 普通 Vite 服务（无阿福环境变量），并启动 5176 阿福对照服务；已停止多余的 5174/5175 临时服务。

---

## 2026-05-06 新增阿福对照前端页面

**问题背景**：需要在现有医学 Demo 前端中尝试搭建左右两栏页面，左侧保留九格医学展示/对话页面，右侧嵌入蚂蚁阿福医学问答网站。用户实测在关闭 VPN 后右侧 iframe 可正常显示，因此该功能应作为新增对照页面保留，同时不能覆盖原来只使用九格模型的默认前端界面。

**代码修改**：
- `g9v_med/src/App.jsx` — 新增 `VITE_ANTAFU_URL` 配置，默认指向 `https://chat.antafu.com`
- `g9v_med/src/App.jsx` — 保留默认 `/` 路由为原九格单独模型界面；新增 `/antafu` 与 `?view=antafu` 作为九格 + 阿福左右对照页面
- `g9v_med/src/App.jsx` — 在侧边栏新增“打开阿福对照页”入口；在对照页右上角新增“九格单独页”和“新窗口打开”入口

**验证结果**：`npm run build` 通过；`App.jsx` 无 IDE linter 报错；Vite dev server 因 5173 已占用自动切到 5174；`/` 和 `/antafu` 均返回页面。用户关闭 VPN 后实测右侧蚂蚁阿福 iframe 可正常显示。构建/启动时提示 Node.js 20.18.2 低于 Vite 建议的 20.19+，以及 bundle chunk 偏大警告，不影响本次验证完成。

---

## 2026-04-26 批量评测脚本与历史管理

**问题背景**：需要用 30 个医学案例（10 类 x 3 例）分别对 Qwen3.5-9B 基座和 G9-V-Med-0417-49000 进行前端可视化评测对比，结果保存在前端历史栏中。旧的聊天历史需要备份隐藏。

**代码修改**：
- `chat_history.db` → `chat_history.db.bak_0425` — 备份旧 DB，服务重启后自动创建全新空库
- `docs/assets/case_images/gmai_case_{5,6,9}.png` — 从 GMAI-MMBench TSV 提取视觉案例图片
- `run_eval_cases.py` — 新建批量评测脚本，包含 30 个结构化案例数据，通过 /chat API 自动发送并保存结果（支持 --dry-run 预览、--api-base 配置）

**验证结果**：dry-run 确认 60 个 session（30 案例 x 2 模型）结构正确；3 张视觉案例图片已提取（1024x1024 PNG）

---

## 2026-04-25 新增 G9-V-Med-0417-49000 模型

**问题背景**：需要将新训练的 0417-49000 checkpoint（基于 Qwen3.5-9B 基座）适配到 Demo 平台，供前端选择使用。

**代码修改**：
- `serve_vllm.py` — 在 `VLLM_MODEL_SPECS` 中新增 `G9-V-Med-0417-49000` 的权重路径配置；在 `MODELS` 中新增对应的 `ModelEndpoint`，走 `VLLM_API_BASE` 托管路径
- `model_config.py` — 在 `AVAILABLE_MODELS` 中新增 `G9-V-Med-0417-49000` 配置，采用 Qwen3.5 推荐采样参数

**验证结果**：代码无 linter 错误，模型路径已确认存在

---

## 2026-04-20 双模型并行部署（单卡独立运行）

**问题背景**：此前 vLLM 以 tensor-parallel=2 模式占用两张 GPU 只跑一个模型，切换模型需要停服重启。需要实现两个模型同时在线、互不干扰，同时保持前端 Demo 和独立 API 调用两种访问方式。

**代码修改**：
- `serve_vllm.py` — 新增 `VLLM_0410_PORT` / `VLLM_0410_API_BASE` 环境变量支持第二个 vLLM 实例；将 `qwen3.5-9B-0410` 从 `VLLM_MODEL_SPECS`（托管模型）移至外部模型，`ModelEndpoint` 指向 8101 端口并预设 `model_id`

**部署变更**：
- GPU 6：`Qwen3.5-9B`，端口 8100，tensor-parallel=1
- GPU 7：`qwen3.5-9B-0410`，端口 8101，tensor-parallel=1
- `serve_vllm.py`（前端 Demo）端口 8000，adopt 8100 上的 Qwen3.5-9B，路由 0410 请求到 8101
- 两个模型均可通过前端 Demo 选择使用，也可作为 OpenAI 兼容 API 独立调用

**验证结果**：两个模型均正常响应；前端 Demo 可在两个模型间自由选择，无需重启

---

## 2026-04-14 统一后端入口与工程优化

**问题背景**：项目存在 `serve.py` 和 `serve_vllm.py` 双后端混淆，README 与实际部署不一致；缺少依赖文件；vLLM 崩溃无日志；SQLite 无 WAL 易锁冲突。

**代码修改**：
- `serve_vllm.py` — 明确为唯一正式后端；新增 `_db_connect()` 统一 DB 连接（WAL + busy_timeout）；vLLM 日志输出到 `runtime_logs/vllm/*.log`；增加 `atexit` / `shutdown` 清理钩子；模型预热迁移到 `startup` 钩子
- `serve.py` — 文件头标明备用入口用途
- `README.md` — 默认启动方式、部署方式、依赖安装全部切换到 `serve_vllm.py`
- `deploy_demo.sh` — 改为启动 `serve_vllm.py`，补充环境变量（`VLLM_LOG_DIR`、`VLLM_GPUS` 等）
- `requirements.txt` — 新增，覆盖默认与备用路径依赖

**验证结果**：后端入口统一，部署脚本与文档一致；认证鉴权、限流、图片存储迁移等留待后续

---

## 2026-04-14 修复前端 Markdown 渲染

**问题背景**：前端 `App.jsx` 中多层正则预处理破坏 Markdown 格式——加粗标题空格被吞、段落分隔被压缩、缺少 GFM 支持、ReactMarkdown 组件不完整。

**代码修改**：
- `g9v_med/src/App.jsx` — `boldSectionHeaders` 改为 `cleanBoldSpaces`（仅清理内部空格不做破坏性转换）；修复 `optimizeBlankLines` 正则；移除 `toMarkdownHeadings` 和 `removeListItemBold` 死代码；ReactMarkdown 添加 `remarkPlugins: [remarkGfm, remarkBreaks]`；补全 h1-h4/ol/blockquote/code/pre/table 等组件样式
- `g9v_med/package.json` — 安装 `remark-gfm`

**验证结果**：表格、加粗、列表、代码块等 Markdown 元素正确渲染

---

## 2026-04-14 med-demo 适配 0410 模型版本

**问题背景**：需要适配 0410 版本模型

**代码修改**：
- 相关配置与代码适配新模型版本（commit `0051aea`）

**验证结果**：0410 模型版本可正常运行

---

## 2026-03-21 固化 0320 优化基线并补充同口径评测

**问题背景**：需要固化 0320 版本的优化基线，并补充同口径评测结果以便对比

**代码修改**：
- 固化优化基线配置与评测脚本（commit `8c9cbc0`）

**验证结果**：评测结果已补充，可供后续版本对比

---

## 2026-03-20 适配 0320 模型

**问题背景**：新增 0320 模型支持

**代码修改**：
- 模型配置与推理适配（commit `75a9b00`）

**验证结果**：0320 模型可正常加载和推理

---

## 2026-03-12 统一 think/system prompt 行为

**问题背景**：不同模型的 think 模式和 system prompt 处理不一致，输出格式不统一

**代码修改**：
- `serve_vllm.py` / `serve.py` — 统一 think/system prompt 行为并恢复三段式输出（commit `722fbe9`）

**验证结果**：各模型 think 模式和输出格式统一

---

## 2026-02-09 自动标题与模板优化

**问题背景**：会话标题需手动设置，不方便；Markdown 模板需要优化

**代码修改**：
- 后端新增 auto-summarized title 功能（commit `d8118b6`）
- 更新 markdown template（commit `8018dea`）

**验证结果**：新会话自动生成摘要标题

---

## 2026-02-06 前端格式化与多模型适配

**问题背景**：前端输出格式需统一为 Markdown，各模型需全部适配

**代码修改**：
- `g9v_med/src/App.jsx` — 前端按格式输出 markdown 形式，强制前端模板
- 后端各模型（qwen3VL、hulumed 等）配置完成（commits `d8bbc7c` ~ `a3582b2`）

**验证结果**：各模型输出均以 Markdown 格式渲染

---

## 2026-01-30 前端 Bug 修复

**问题背景**：前端滚动条有 bug，历史记录不显示模型名

**代码修改**：
- `g9v_med/src/App.jsx` — 修复滚动条 bug，历史记录中显示模型名（commit `3482080`）

**验证结果**：滚动条正常，历史记录可见模型标识

---

## 2026-01-29 项目初始化

**问题背景**：搭建医学影像多模态对话 Demo

**代码修改**：
- `serve.py` — FastAPI 后端初始版本
- `g9v_med/` — React + Ant Design 前端
- `model_config.py` — 模型配置（qwen3vl、9g4b）
- 新添适配 hulumed 和 lingshu32B（commits `a53f691` ~ `15ca079`）

**验证结果**：qwen3vl、9g、hulumed、lingshu32B 均可正常运行
