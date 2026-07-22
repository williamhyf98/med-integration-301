# med-integration-301

医学多模态集成仓。当前主功能在 `apps/dialogue`（前端 + 后端推理服务）。

## 启停

- `bash start.sh` / `bash stop.sh`（仓库根目录）
- 实现位于 `shared/deploy-scripts/`

## 约定

- 默认远程 122B：`DEMO_SKIP_MODEL_STARTUP=1`
- 不要直接覆盖 `apps/dialogue/backend/chat_history.db`
- `zcs` / `med-mas` 目前仅为占位目录
