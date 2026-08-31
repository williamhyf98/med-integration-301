# med-integration-301

医学多模态**集成仓**：同一仓库内并列运行多个前端/后端，经统一网关按路径对外提供服务。

| 子系统 | 目录 | 说明 |
|--------|------|------|
| **dialogue** | `apps/dialogue` | 对话助手（默认入口） |
| **med-trauma** | `apps/med-trauma` | 战创伤救治研判演示（旁路） |
| **med-mas** | `apps/med-mas` | 多源输入辅助诊疗（旁路） |

侧栏在子系统之间**同域跳转**，不把 trauma / mas 合并进 dialogue 的 React 树。

---

## 快速开始

### 一键全栈（推荐）

```bash
cd /path/to/med-integration-301
bash start-all.sh
# 停止
bash stop-all.sh
```

会依次拉起 dialogue + med-trauma + med-mas + 统一网关。

| 选项 | 说明 |
|------|------|
| `GATEWAY_PORT=5080 bash start-all.sh` | 覆盖 `.env` 里的网关端口 |
| `SKIP_GATEWAY=1 bash start-all.sh` | 只起子系统，不起网关 |

统一入口（网关端口为 `<gw>`，默认尝试 `80`，无权限回落 `4080`；也可在根目录 `.env` 里设 `GATEWAY_PORT`）：

- 对话：`http://<host>:<gw>/dialogue/`
- 战创伤：`http://<host>:<gw>/med-trauma/`
- 多源输入：`http://<host>:<gw>/med-mas/`

### 只起单个子系统

```bash
bash start.sh                  # dialogue（默认前端 :5140 / 后端 :8110）
bash start-med-trauma.sh       # med-trauma（默认 :5141 / :8111）
bash start-med-mas.sh          # med-mas（默认 :5142 / :8112）

# dialogue 启动时顺带拉起旁路应用
START_MED_TRAUMA=1 bash start.sh
START_MED_MAS=1 bash start.sh
```

```bash
bash stop.sh                   # 默认停 dialogue + med-trauma + med-mas
bash stop-med-trauma.sh
bash stop-med-mas.sh
SKIP_MED_TRAUMA_STOP=1 bash stop.sh
SKIP_MED_MAS_STOP=1 bash stop.sh
```

### 统一网关（单独启动）

子系统先起来后：

```bash
bash start-gateway.sh
# 或系统 Nginx：
# sudo nginx -c "$PWD/deploy/nginx/med-integration-301.conf"
```

---

## 端口与路由

进程默认只监听本机；对外由网关转发。默认端口如下，**全部可在仓库根 `.env` 改**（改完 `bash stop-all.sh && bash start-all.sh`）。命令行 `GATEWAY_PORT=...` 等会覆盖 `.env`。

| 服务 | 前端 | 后端 API |
|------|------|----------|
| dialogue | `DIALOGUE_FRONTEND_PORT`（默认 5140）→ `/dialogue/` | `DIALOGUE_BACKEND_PORT`（默认 8110）→ `/api/dialogue/` |
| med-trauma | `MED_TRAUMA_FRONTEND_PORT`（默认 5141）→ `/med-trauma/` | `MED_TRAUMA_API_PORT`（默认 8111）→ `/api/med-trauma/` |
| med-mas | `MED_MAS_FRONTEND_PORT`（默认 5142）→ `/med-mas/` | `MED_MAS_API_PORT`（默认 8112）→ `/api/med-mas/` |
| 网关 | `GATEWAY_PORT`（不填：非 root 4080 / root 80） | — |

端口被占用时请改 `.env` 再启动；Vite 开了 `strictPort`，不会自动换口（避免和网关配置脱节）。若走系统 Nginx，还需同步改 `deploy/nginx/med-integration-301.conf`。

网关非 root 默认回落 **`:4080`**。

对话前端「系统配置」可开 **RAG 模式**（战创伤教材检索）；环境变量见根目录 `.env.example` 的 `WAR_TRAUMA_*`（默认 `WAR_TRAUMA_MIN_SCORE=0.75`）。离线包组装见 `offline/`（输出目录名仍为 `med-integration-offline`，含 RAG 语料）。

```text
/                 → 302 → /dialogue/
/dialogue/        → 对话前端
/med-trauma/      → 战创伤前端
/med-mas/         → 多源输入前端
/api/dialogue/*   → dialogue 后端
/api/med-trauma/* → trauma 后端
/api/med-mas/*    → med-mas 后端（rewrite：/api/med-mas/X → /api/X；healthz 特例）
```

直连子系统（不经网关）时，前端 base 仍带路径前缀，例如：

- `http://<host>:5140/dialogue/`
- `http://<host>:5141/med-trauma/`
- `http://<host>:5142/med-mas/`

---

## 项目结构

```text
med-integration-301/
├── README.md / AGENTS.md
├── start-all.sh / stop-all.sh          # 根目录：薄封装入口（推荐日常使用）
├── start.sh / stop.sh
├── start-med-trauma.sh / stop-med-trauma.sh
├── start-med-mas.sh / stop-med-mas.sh
├── start-gateway.sh
├── shared/
│   ├── deploy-scripts/                 # 启停脚本的真实实现
│   ├── gateway/                        # Node 统一网关
│   └── ui-theme/
├── apps/
│   ├── dialogue/                       # 对话助手
│   ├── med-trauma/                     # 战创伤（含 start-backend / start-dev）
│   └── med-mas/                        # 多源输入（含 start-all / 巡检脚本）
├── deploy/nginx/                       # 系统 Nginx 配置（可选）
├── docker/                             # compose / 入口；med-mas 等为预留
├── docs/                               # 部署 SOP、模型切换、API 等
└── run/                                # 运行时 pid / 日志（本地生成）
```

### 脚本怎么读

| 位置 | 角色 |
|------|------|
| **仓库根目录 `*.sh`** | 对外入口：一行 `exec` 到 `shared/deploy-scripts/`，方便文档与习惯 |
| **`shared/deploy-scripts/`** | 真正逻辑（tmux、端口、环境变量） |
| **`apps/*/start-*.sh` 等** | 子系统本地前后端；可被 shared 脚本调用，也可单独调试 |

日常优先用根目录 `start-all.sh` / `start-*.sh`，无需进入 apps 找脚本。

---

## 各子系统要点

### dialogue（对话助手）

- 默认远程 122B：`DEMO_SKIP_MODEL_STARTUP=1`（不在本机拉本地 vLLM）
- 前端 / 后端：`apps/dialogue/frontend`、`apps/dialogue/backend`
- 详细运维与模型切换见 `docs/模型切换指南.md`、`apps/dialogue/docs/`

### med-trauma（战创伤）

- 救治研判：案例选择自动填文本/影像/场景，分析走真实模型；新建伤员与历史处置记录保留
- 配置：`apps/med-trauma/backend/.env`（如 `VLLM_G9V_*`）
- 本地单独起：`apps/med-trauma/start-backend.sh`、`start-dev.sh`
- 说明：`apps/med-trauma/README.md`、`START_STOP.md`

### med-mas（多源输入辅助诊疗）

- 共用远程 LLM 配置（见 `apps/med-mas/.env`：`LLM_*`、`RAG_*` 等）
- 集成栈：`bash start-med-mas.sh`（内部调用 `apps/med-mas/start-all.sh`）
- 巡检 / 冒烟：`apps/med-mas/scripts/preflight.sh`、`test_llm.sh`、`test_rag.sh` 等
- 说明：`apps/med-mas/README.md`

---

## 配置速查

| 应用 | 主要配置 |
|------|----------|
| dialogue | 环境变量 / `deploy_demo.sh` 默认远程 122B |
| med-trauma | `apps/med-trauma/backend/.env` |
| med-mas | `apps/med-mas/.env` |
| 网关 / 全栈端口 | 根目录 `.env`（`GATEWAY_PORT`、`DIALOGUE_*`、`MED_TRAUMA_*`、`MED_MAS_*`）；或 `deploy/nginx/med-integration-301.conf` |

侧栏跳转可用前端环境变量覆盖（按各 app 的 Vite 约定），例如 trauma / mas 的对外 URL。

---

## 文档索引

| 文档 | 内容 |
|------|------|
| [`docs/离线Docker部署-x86-4090.md`](docs/离线Docker部署-x86-4090.md) | **无网 x86/4090 Docker 打包与部署主线**（推荐按此执行） |
| [`docs/离线整目录拷贝部署清单.md`](docs/离线整目录拷贝部署清单.md) | 不用 Docker：本机先做自包含 `offline-copy/`，再整目录拷到离线机 |
| `docs/部署SOP.md` | 有网开发机部署与启停（tmux） |
| `docs/模型切换指南.md` | dialogue 模型切换 |
| `docs/API对接文档.md` | API 对接 |
| `AGENTS.md` | Cursor / Agent 协作入口 |
| `apps/*/README.md` | 各子系统细节 |

---

## 说明

- 本仓库用于演示与集成联调，**不能替代**临床诊断或救治决策。
- dialogue 内旧内嵌诊断工作区已改为跳转旁路应用；dialogue 自身的战创伤相关 API（如有）仍独立存在。
- Docker compose 中部分服务可能仅为预留 upstream，以当前 `start-*.sh` 与网关配置为准。
