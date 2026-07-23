# med-mas · 前端（React 19 + Vite + Ant Design 6）

组长 `G9-V-Med-Demo/g9v_med` 项目的本地维护副本；只保留跟"文件夹上传-显示-诊断"
主链路相关的组件，删掉了原版复杂的聊天/多任务模式/模型加载入口。

- 主入口 `src/App.jsx` = 极简 wrapper（唯一渲染 `DiagnosisWorkspace`）
- 主组件 `src/DiagnosisWorkspace.jsx` = 三栏诊疗工作区
- 3D/表格/战伤等辅助组件（Gallery3D / MedSlideshow / TableDigitizer /
  WarTraumaDemo）源文件保留但未挂载到 App，需要时可从旧 App.jsx 恢复

## 与 med-mas 后端契约

后端在 `backend/api/diagnosis_routes.py` 里用 `prefix="/api"` 暴露 8 个端点：

| 前端调用 | 用途 |
|---|---|
| `POST /api/diagnosis/parse-sources` (multipart files + rel_paths) | 上传病例（含 DICOM）落 `data/uploads/upload_<uuid>/`，返回 case_id + sources + summaries |
| `GET /api/diagnosis/cases` | 列出服务器/上传全部病例 |
| `GET /api/diagnosis/sample-case?case_id=X` | 加载单例展示 |
| `GET /api/diagnosis/source-view?case_id&rel` | 查看某源文件（XML 全文 / DICOM 列表） |
| `GET /api/diagnosis/dicom-frame?case_id&rel&frame&max_side` | DICOM 单帧 PNG |
| `POST /api/diagnosis/generate-plan` (form: case_id, chief_complaint) | 触发完整 workflow，返回 9 段 Markdown 报告 |
| `GET /api/diagnosis/report/{case_id}` | 从 SQLite 读回历史报告 |
| `POST /api/diagnosis/batch` | 40 例并发批处理 |

**关键实现细节**：
- `DiagnosisWorkspace.ingestFiles` 把**所有文件**（含 DICOM）都上传后端；后端
  按 `rel_paths` 保留原目录结构落盘到 `data/uploads/upload_<uuid>/`，
  于是完整病例目录 mirror 到服务器磁盘
- `DiagnosisWorkspace.generatePlan` 传 `case_id`（`caseData.server_case_id
  || caseData.case_id`）；后端从磁盘 case_dir 读完整 bundle → LangGraph
  workflow → 9 段 Markdown
- `vite.config.js` proxy `/api` `/static` `/healthz` 到 `http://127.0.0.1:8081`
  （不 rewrite，保留 `/api` 前缀；服务器上 8080 被战创伤 demo 占用故改 8081）

## 本地跑起来

```bash
# 首次
cd frontend
npm install                # ~5-10 min

# 起前端（默认 5173；host 0.0.0.0 让服务器演示可外网访问）
npm run dev
# 或指定端口
npm run dev -- --port 5173 --host
```

**后端要先起在 8080**：`bash scripts/start.sh`（med-mas 项目根）。

## 环境变量

`.env.example` 里的 `VITE_API_BASE=/api` 是默认（走 vite proxy）。
如需前端直连远端后端（跨域）：

```bash
export VITE_API_BASE="http://<后端IP>:8080/api"
npm run dev
```

## 生产打包

```bash
cd frontend
npm run build          # 产出 dist/
# dist/ 是纯静态文件，可用 nginx 托管，或让后端挂 StaticFiles(dist/)
```

## Git

`node_modules/`、`dist/`、`.vite/` 都在项目根 `.gitignore` 中忽略；
源码文件正常 commit。
