# med-integration-301

医学多模态集成仓（301）。已落地 **dialogue** 对话助手、旁路 **med-trauma** 战创伤演示，以及旁路 **med-mas** 多源输入辅助诊疗；`zcs` 仍为占位。Docker compose 中 med-mas 仅预留接口。

## 项目结构

```text
med-integration-301/
├── README.md
├── start.sh / stop.sh                 # dialogue 启停（可选 START_MED_TRAUMA / START_MED_MAS）
├── start-med-trauma.sh / stop-med-trauma.sh
├── start-med-mas.sh / stop-med-mas.sh
├── start-gateway.sh                   # 统一入口网关（Node :80 / :3080）
├── docker/                            # compose；med-mas 为预留 upstream
├── apps/
│   ├── dialogue/                      # 对话助手 :5173 / :8000（默认入口）
│   ├── med-trauma/                    # 战创伤演示 :5180 / :8080（旁路）
│   ├── med-mas/                       # 多源输入 :5175 / :8081（旁路）
│   └── zcs/                           # 占位
├── shared/deploy-scripts/
└── docs/
```

## 快速启动

### 一键全栈（推荐）

一次拉起 dialogue + med-trauma + med-mas + 统一网关：

```bash
cd /local_data/huojianfan/med-integration-301
bash start-all.sh
# 停止：bash stop-all.sh
```

- 网关默认尝试 `:80`，无权限时自动回落 `:3080`
- 指定端口：`GATEWAY_PORT=3080 bash start-all.sh`
- 只起子系统、不起网关：`SKIP_GATEWAY=1 bash start-all.sh`
- 统一入口：`http://<host>:<gw>/dialogue/` · `/med-trauma/` · `/med-mas/`

### 对话助手（默认远程 122B）

```bash
cd /local_data/huojianfan/med-integration-301
bash start.sh
```

- 前端：http://\<host\>:5173/dialogue/
- 后端文档：http://\<host\>:8000/docs

### 战创伤演示（独立双栈）

侧栏「战创伤演示」会跳转到 `/med-trauma/`（网关端口）或 `:5180/med-trauma/`（直连）；可用 `VITE_WAR_TRAUMA_APP_URL` 覆盖。需先启动 trauma 服务：

```bash
bash start-med-trauma.sh
# 或一并启动：START_MED_TRAUMA=1 bash start.sh
```

- 前端：http://\<host\>:5180/med-trauma/
- 后端文档：http://\<host\>:8080/docs
- 配置：`apps/med-trauma/backend/.env`（`VLLM_G9V_*`）

### 多源输入辅助诊疗（med-mas，独立双栈）

侧栏「多源输入辅助诊疗助手」跳转到 `/med-mas/`（网关）或 `:5175/med-mas/`（直连）；可用 `VITE_MED_MAS_APP_URL` 覆盖。共用现有远程 122B；内置样例病例 FA001。

```bash
bash start-med-mas.sh
# 或一并启动：START_MED_MAS=1 bash start.sh
```

- 前端：http://\<host\>:5175/med-mas/
- 后端文档：http://\<host\>:8081/docs
- 配置：`apps/med-mas/.env`（`LLM_*` / `RAG_ENABLED` 等）
- 顶栏「返回对话助手」→ `/dialogue/` 或 `:5173/dialogue/`

```bash
bash stop.sh                 # 默认停 dialogue + med-trauma + med-mas
bash stop-med-mas.sh         # 仅停 med-mas
SKIP_MED_MAS_STOP=1 bash stop.sh   # 不停 med-mas
SKIP_MED_TRAUMA_STOP=1 bash stop.sh
```

详见 `docs/部署SOP.md`、`docs/模型切换指南.md`、`docs/API对接文档.md`。

**说明**：dialogue 内旧内嵌 DiagnosisWorkspace 已改为跳转；「战创伤诊断」任务与 dialogue API `/war-trauma/analyze` 不受影响。

## 统一入口（对外 :80）

Nginx / Node 网关按路径分发（内部进程仍占用 5173/8000/5180/8080/5175/8081，不对公网暴露）：

```text
/                 → 302 → /dialogue/
/dialogue/        → 对话前端（默认入口）
/med-trauma/      → 战创伤前端
/med-mas/         → 多源输入前端
/api/dialogue/*   → 对话后端 :8000
/api/med-trauma/* → 战创伤后端 :8080
/api/med-mas/*    → 多源输入后端 :8081（rewrite：/api/med-mas/X → /api/X；healthz 特例）
```

```bash
# 先起子系统
bash start.sh
bash start-med-trauma.sh
bash start-med-mas.sh
# 再起网关（默认 :80；无权限时 GATEWAY_PORT=3080）
bash start-gateway.sh
# 系统 Nginx（可选）：sudo nginx -c $PWD/deploy/nginx/med-integration-301.conf
```

侧栏「战创伤演示」「多源输入」均为同域跳转。
