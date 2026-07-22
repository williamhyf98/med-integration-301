# med-integration-301

医学多模态集成仓。当前主功能在 `apps/dialogue`（前端 + 后端推理服务）。

## Cursor 协作入口

1. 自动加载 `.cursor/rules/project-memory.mdc`
2. 第一次接触：`.cursor/skills/g9v-med-demo-quickstart/SKILL.md`
3. 启动 / 排查：`.cursor/skills/g9v-med-demo-ops/SKILL.md`
4. 改模型 / 前端 / Think / DB：`.cursor/skills/g9v-med-demo-guide/SKILL.md`
5. 战创伤 RAG（5177）：`.cursor/skills/war-trauma-rag-demo/SKILL.md`

## 启停

- `bash start.sh` / `bash stop.sh`（仓库根目录）
- 实现位于 `shared/deploy-scripts/`

## 约定

- 默认远程 122B：`DEMO_SKIP_MODEL_STARTUP=1`
- 不要直接覆盖 `apps/dialogue/backend/chat_history.db`
- `zcs` / `med-mas` 目前仅为占位目录
- 进度文档在 `apps/dialogue/docs/`（todo / changelog / 实验记录）
