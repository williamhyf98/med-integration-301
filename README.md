# med-integration-301

医学多模态集成仓（301）。已落地 **dialogue** 对话助手与旁路接入的 **med-trauma** 战创伤演示；`zcs` / `med-mas` 仍为占位。

## 项目结构

```text
med-integration-301/
├── README.md
├── start.sh / stop.sh                 # dialogue 启停
├── start-med-trauma.sh / stop-med-trauma.sh
├── start-gateway.sh                   # 统一入口网关
├── docker/
├── apps/
│   ├── dialogue/                      # 对话助手 :5173 / :8000（默认入口）
│   ├── med-trauma/                    # 战创伤演示 :5180 / :8080（旁路）
│   ├── zcs/                           # 占位
│   └── med-mas/                       # 占位
├── shared/deploy-scripts/
└── docs/
```

## 快速启动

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

```bash
bash stop.sh                 # 默认同时停 dialogue + med-trauma
bash stop-med-trauma.sh      # 仅停 med-trauma
SKIP_MED_TRAUMA_STOP=1 bash stop.sh   # 只停 dialogue
```

详见 `docs/部署SOP.md`、`docs/模型切换指南.md`、`docs/API对接文档.md`。

**说明**：dialogue 内旧 `WarTraumaDemo.jsx` 入口已切断，仅保留文件；「战创伤诊断」任务与 dialogue API `/war-trauma/analyze` 不受影响。

## 统一入口（对外 :80）

Nginx / Node 网关按路径分发（内部进程仍占用 5173/8000/5180/8080，不对公网暴露）：

```text
/                 → 302 → /dialogue/
/dialogue/        → 对话前端（默认入口）
/med-trauma/      → 战创伤前端
/med-mas/         → 重症占位页
/api/dialogue/*   → 对话后端 :8000
/api/med-trauma/* → 战创伤后端 :8080
/api/med-mas/*    → 503 占位
```

```bash
# 先起子系统
bash start.sh
bash start-med-trauma.sh
# 再起网关（默认 :80；无权限时 GATEWAY_PORT=3080）
bash start-gateway.sh
# 系统 Nginx（可选）：sudo nginx -c $PWD/deploy/nginx/med-integration-301.conf
```

侧栏「战创伤演示」同域跳转 `/med-trauma/`。
