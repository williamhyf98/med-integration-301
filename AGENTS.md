# med-integration-301

医学多模态集成仓。当前主功能在 `apps/dialogue`（前端 + 后端推理服务）。

## Cursor 协作入口

1. 自动加载 `.cursor/rules/project-memory.mdc`
2. 第一次接触：`.cursor/skills/g9v-med-demo-quickstart/SKILL.md`
3. 启动 / 排查：`.cursor/skills/g9v-med-demo-ops/SKILL.md`
4. 改模型 / 前端 / Think / DB：`.cursor/skills/g9v-med-demo-guide/SKILL.md`
5. 战创伤 RAG（5177）：`.cursor/skills/war-trauma-rag-demo/SKILL.md`

## 启停

- `bash start-all.sh` / `bash stop-all.sh`（一键全栈：dialogue + trauma + med-mas + gateway）
- `bash start.sh` / `bash stop.sh`（dialogue；仓库根目录）
- `bash start-med-trauma.sh` / `bash stop-med-trauma.sh`（旁路战创伤演示）
- `bash start-med-mas.sh` / `bash stop-med-mas.sh`（旁路多源输入辅助诊疗）
- `START_MED_TRAUMA=1 bash start.sh` 可一并启动 med-trauma
- `START_MED_MAS=1 bash start.sh` 可一并启动 med-mas
- 实现位于 `shared/deploy-scripts/`

## 约定

- 默认远程 122B：`DEMO_SKIP_MODEL_STARTUP=1`
- 不要直接覆盖 `apps/dialogue/backend/chat_history.db`
- 战创伤演示在 `apps/med-trauma`（旁路 :5141/:8111，URL base `/med-trauma/`）；侧栏跳转，不合并进 dialogue React
- 多源输入在 `apps/med-mas`（旁路 :5142/:8112，URL base `/med-mas/`，API `/api/med-mas`）；侧栏「多源输入」跳转；顶栏「返回对话助手」
- 战创伤 RAG：系统配置可开关「RAG 模式」；语料/向量路径与阈值见根目录 `.env.example` 的 `WAR_TRAUMA_*`（默认 `WAR_TRAUMA_MIN_SCORE=0.75`）
- 默认端口：网关非 root 回落 `4080`；dialogue/trauma/mas 后端 `8110/8111/8112`（均可在根 `.env` 改）
- `zcs` 目前仅为占位目录；Docker compose 中 med-mas 仅预留 upstream
- 进度文档在 `apps/dialogue/docs/`（todo / changelog / 实验记录）
