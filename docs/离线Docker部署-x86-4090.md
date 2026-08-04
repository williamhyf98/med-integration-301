# med-integration-301 离线 Docker 部署指南（x86 · RTX 4090）

> **文档用途**：作为后续实施任务的唯一主线。所有改动、打包、迁移、上线验收，均以本文为准，并始终核对「目标服务器是否适配」。  
> **状态**：规划已定，仓库内 Docker 仍为骨架；按文末「任务清单」逐步落地。  
> **最后约定更新**：2026-07-24

---

## 0. 目标与边界（已确认）

### 0.1 目标机

| 项 | 约定 |
|----|------|
| 架构 | **x86_64**（Intel/AMD） |
| GPU | **NVIDIA RTX 4090**（用于 **本机 vLLM 推理**，不跑在应用容器里） |
| 网络 | **无外网**（air-gapped）；镜像与依赖须在有网机构建并整包拷贝 |
| 部署方式 | Docker Compose 一键起应用栈；模型单独部署 |

### 0.2 已确认产品决策

| 项 | 决策 | 含义 |
|----|------|------|
| 大模型 | 服务器另下 **27B** 权重，本机起 **vLLM** | 应用镜像 **不打包** 模型权重；只通过 OpenAI 兼容 API 连接 |
| RAG | **本次不部署** | med-mas 关闭 RAG；不打包 Redis/RAG 服务依赖链路 |
| 3D / M3D | **本次不打包** | 见 §0.3；生产前端建议 `VITE_STABLE_DEMO=true` 隐藏入口 |

> **4090 显存前提**：单张 RTX 4090 通常只有 24GB 显存，27B 模型的 FP16/BF16 权重约需 54GB，不能直接单卡加载。目标机必须使用经验证的 AWQ/GPTQ/其他低比特量化权重，或改用多卡张量并行；具体量化格式、显存占用、上下文长度和并发能力须在交付前单独压测。

### 0.3 什么是 3D / M3D？本系统是否在用？

| 概念 | 说明 |
|------|------|
| **3D 影像** | `apps/dialogue` 内上传/浏览 CT 体数据（如 `.nii`），切片展示并可在对话中提问 |
| **M3D** | 独立推理服务（默认 `:8200`，`m3d_service.py` / `start_m3d_stack.sh`），专门做 3D 体数据问答 |

- 代码存在于 **dialogue**，**不是** med-trauma / med-mas 主路径。  
- `start-all.sh` **不会**自动启动 M3D。  
- 稳定演示可用 `VITE_STABLE_DEMO=true` 隐藏「3D 影像画廊」等入口。  
- **结论：本次离线包可不含 M3D 权重与服务；不影响三应用主流程。**

### 0.4 明确不在本次范围

- 不把 122B / 实验室 `10.31.112.47` 写进默认配置。  
- 不在应用镜像内嵌 vLLM + 27B 权重（权重与 vLLM 由目标机自行准备）。  
- 不部署 UltraRAG / MedRAS / 外置向量库。  
- 不部署 M3D / 3D 画廊服务依赖。  
- 不以 Vite `npm run dev` + bind-mount 作为生产形态。

---

## 1. 目标架构

```text
                    ┌─────────────────────────────────────┐
  浏览器 ──────────►│  nginx（容器）:80 或宿主机映射端口     │
                    │  静态：/dialogue /med-trauma /med-mas │
                    │  API： /api/dialogue|med-trauma|mas  │
                    └───────────────┬─────────────────────┘
                                    │
          ┌─────────────────────────┼─────────────────────────┐
          ▼                         ▼                         ▼
   dialogue-backend          trauma-backend              mas-backend
   （容器 :8110）              （容器 :8111）               （容器 :8112）
          │                         │                         │
          └─────────────────────────┴─────────────────────────┘
                                    │
                                    │ OpenAI-compatible HTTP
                                    ▼
                    ┌─────────────────────────────────────┐
                    │  宿主机 vLLM（27B）                   │
                    │  例：http://172.17.0.1:8000/v1        │
                    │  或 host.docker.internal:8000         │
                    │  （GPU 4090，不进应用 Compose）        │
                    └─────────────────────────────────────┘
```

### 1.1 路径约定（与现网一致，容器内勿改成宿主机绝对路径）

| 对外路径 | 用途 |
|----------|------|
| `/` | 302 → `/dialogue/` |
| `/dialogue/` | 对话前端静态资源 |
| `/med-trauma/` | 战创伤前端静态资源 |
| `/med-mas/` | 多源输入前端静态资源 |
| `/api/dialogue/` | → dialogue-backend（剥前缀） |
| `/api/med-trauma/` | → trauma-backend（剥前缀） |
| `/api/med-mas/` | → mas-backend（`/api/med-mas/X` → `/api/X`；healthz 特例） |

前端 Vite `base` 已是 `/dialogue/`、`/med-trauma/`、`/med-mas/`，**同域 Nginx 托管时保持即可**。

### 1.2 目标机适配总原则（贯穿全文）

后续每一步实施时，必须自检：

1. **CPU**：镜像与 wheel 均为 **linux/amd64**；禁止在 ARM 构建机上打未声明平台的镜像直接拷到 x86。  
2. **GPU**：仅宿主机 vLLM 使用 4090；**应用容器默认不申请 GPU**（除非将来明确要改）。  
3. **无网**：构建期在有网机完成；目标机只 `docker load` + 本地文件，**禁止**运行时 `docker pull` / `pip install` / `npm install`。  
4. **路径**：容器内用相对布局 + **环境变量**；禁止写死 `/home/huojianfan/...`、`/local_data/...`、`/root/miniconda3/...`。  
5. **LLM**：所有默认远程 IP（如 `10.31.112.47`）改为可配置；目标机填本机 vLLM 地址与 **27B 的 model id**。  
6. **端口**：避免与目标机已占用端口冲突；对外只暴露 Nginx（及可选 vLLM 端口，建议仅本机或内网）。

---

## 2. 现状差距（仓库真实情况）

| 区域 | 现状 | 离线生产需要 |
|------|------|--------------|
| [`docker/docker-compose.yml`](../docker/docker-compose.yml) | 仅 dialogue 骨架；前端为 **Vite dev + 挂载** | 三后端 + Nginx；前端 **静态构建** |
| [`docker/Dockerfile`](../docker/Dockerfile) | CUDA 占位；`pip install` 注释掉 | 可复现的多阶段构建 + 离线 wheel |
| [`docker/nginx.conf`](../docker/nginx.conf) | trauma/mas upstream 不完整 | 完整三应用 + 静态根 |
| 根目录 `start-*.sh` | 依赖宿主机 miniconda / node22 绝对路径 | Docker 路径不依赖这些脚本；或另写 `docker-*.sh` |
| 默认 LLM | `10.31.112.47:8000` / 122B | env：本机 27B |
| dialogue 模型管理 | 已收敛为单个外部模型，`VLLM_MODEL_SPECS={}`，不会再触发本地 vLLM 子进程 | Compose 注入 27B 的名称、API 地址和 model id |
| med-mas | 可接 RAG | `RAG_ENABLED=0` |
| 交付物 | 无 `docker save` SOP | 完整离线 tar + 说明 |

---

## 3. 有网构建机 vs 无网目标机

| | 有网构建机（打包） | 无网目标机（4090） |
|--|-------------------|-------------------|
| 作用 | 拉基础镜像、装依赖、build 前端、导出 tar | `docker load`、配置 `.env`、起 vLLM、`compose up` |
| 架构 | **必须 amd64**（与目标一致） | amd64 + NVIDIA Driver + NVIDIA Container Toolkit（若容器要用 GPU；本方案应用容器可不用） |
| 网络 | 需要访问镜像源 / PyPI / npm（或内网镜像缓存） | **无外网** |
| 产出 | 应用镜像 tar、推理栈离线包、Compose/env/运维脚本、版本清单与校验值 | 运行中的服务 |

建议目录（构建机）：

```text
offline-bundle/
├── images/
│   ├── med-integration-301-images.tar
│   └── vllm-runtime-image.tar          # 若推理栈采用独立容器
├── deploy/
│   ├── docker-compose.offline.yml
│   ├── start.sh
│   ├── stop.sh
│   ├── status.sh
│   ├── preflight.sh
│   ├── backup.sh
│   └── restore.sh
├── env/
│   └── .env.offline.example
├── inference/
│   ├── README.md                       # vLLM 启动参数、兼容矩阵、systemd/容器方式
│   ├── start-vllm.sh
│   └── model-checksums.sha256          # 权重可单独运输，但必须有完整清单与校验值
├── docs/
│   └── 离线Docker部署-x86-4090.md   # 本文副本
├── VERSION                            # 发布版本、Git commit、构建时间、镜像 digest
├── manifest.txt                       # 交付文件清单
└── checksums.sha256                   # 除大模型权重外，覆盖交付包全部文件
```

目标机启动不应依赖完整源码仓库；`deploy/` + `env/` + 已导入镜像应足以管理应用栈。27B 权重允许通过独立介质交付，但 tokenizer、processor、配置、chat template、自定义代码及校验清单必须完整，运行时不得尝试联网补文件。

---

## 4. 实施阶段与任务拆解

以下按顺序执行；每阶段结束有「目标机适配检查」。

---

### 阶段 A — 配置与约定（不改业务逻辑）

**目标**：所有「实验室写死项」变成环境变量；文档与示例 env 对齐 27B + 关 RAG。

#### A1. 环境变量清单（应用栈）

建议统一放入 Compose `env_file` 或 `environment`（名称可按各后端现有变量微调，但语义如下）：

| 变量 | 用途 | 目标机示例 |
|------|------|------------|
| dialogue：`DIALOGUE_MODEL_API_BASE` | OpenAI 兼容 API 根路径 | `http://host.docker.internal:8000/v1` |
| dialogue：`DIALOGUE_MODEL_NAME` / `DIALOGUE_MODEL_ID` | 前端模型键名 / 请求 vLLM 时的实际 model id | 实际 27B 的 id |
| med-trauma：`VLLM_G9V_BASE_URL` / `VLLM_G9V_MODEL` | vLLM 地址 / model id | 同一 27B 地址与 id |
| med-mas：`LLM_API_BASE` / `LLM_MODEL_NAME` | vLLM 地址 / model id | 同一 27B 地址与 id |
| `DEMO_SKIP_MODEL_STARTUP` | dialogue 不在本进程内加载本地 vLLM | `1` |
| `RAG_ENABLED` | med-mas | `0` |
| `VITE_STABLE_DEMO` | **构建期**注入前端 | `true` |
| `VITE_ENABLE_RAG_DEMO` | dialogue 前端 RAG 演示入口 | 不设置或 `false` |
| `TZ` | 时区 | `Asia/Shanghai` |

三后端使用的 model id 必须与宿主机 vLLM 的 `--served-model-name` **逐字一致**。当前开发环境暂用 122B；切换 27B 时必须同时更新上述三组 model id，不能只改其中一个应用。

dialogue 已完成单模型收敛：`GET /models` 只返回一个外部模型，前端下拉随之只显示一个模型；本地托管模型规格表为空，因此不会执行写死 conda 路径/GPU 池的 vLLM spawn。切换 27B 只需修改 `DIALOGUE_MODEL_NAME`、`DIALOGUE_MODEL_API_BASE`、`DIALOGUE_MODEL_ID`。

**禁止**再把下列内容写死进镜像默认值：

- `http://10.31.112.47:8000`
- `/home/huojianfan/miniconda3/...`
- `/local_data/work/...`、`/fast_share/...` 等权重路径（应用侧不需要）

#### A2. 宿主机访问方式（容器 → 本机 vLLM）

目标机任选其一（优先测通再写进 `.env`）：

1. Docker Compose：`extra_hosts: ["host.docker.internal:host-gateway"]`，API = `http://host.docker.internal:<vllm_port>/v1`  
2. 使用 docker0 网关 IP（常见 `172.17.0.1`）  
3. 使用宿主机内网 IP（若策略要求）

**适配检查**：在**应用容器内** `curl -sS http://.../v1/models` 必须成功；仅在宿主机 curl 成功不够。

#### A3. 产出物

- [`docker/.env.offline.example`](../docker/.env.offline.example)（待创建）  
- 更新 README 链接到本文  

---

### 阶段 B — 前端生产构建（静态资源）

**目标**：三套 `dist/`，base 路径正确，无运行时 npm。

| App | 源码 | `base` | 构建建议 |
|-----|------|--------|----------|
| dialogue | `apps/dialogue/frontend` | `/dialogue/` | `VITE_STABLE_DEMO=true npm run build` |
| med-trauma | `apps/med-trauma/frontend` | `/med-trauma/` | `npm run build` |
| med-mas | `apps/med-mas/frontend` | `/med-mas/` | `npm run build` |

#### B1. 多阶段 Dockerfile 模式（推荐）

```text
stage: node:22-bookworm  →  npm ci → npm run build
stage: 最终镜像          →  仅 COPY dist 到 nginx 或共享 volume
```

本方案默认在**有网构建机**构建最终镜像，因此直接使用仓库已有的三个 `package-lock.json` 执行 `npm ci`，目标机不运行 npm。只有在“构建机本身也无网”时，才额外准备 npm cache 并使用 `npm ci --offline`。

- 禁止把开发机 `node_modules` 直接复制进最终镜像；构建阶段按 lockfile 重新安装，最终镜像只保留 `dist/`。  
- **构建平台 `linux/amd64`**（esbuild 等含原生二进制）。  

#### B2. 适配检查

- 打开 `/dialogue/` 无白屏；静态资源 URL 前缀正确。  
- 侧栏跳转 `/med-trauma/`、`/med-mas/` 同域可用。  
- API 请求打到 `/api/...` 而非绝对实验室域名。
- dialogue 构建时不设置 `VITE_ENABLE_RAG_DEMO=true`；确认深度搜索/RAG 入口不可见且请求固定发送 `enable_rag=false`。

---

### 阶段 C — 后端镜像（Python）

**目标**：三后端镜像可在无网机启动；依赖全部预装。

| 服务 | 依赖文件 | 端口（容器内） |
|------|----------|----------------|
| dialogue-backend | `apps/dialogue/backend/requirements.txt`（或仓库统一 requirements） | 8110 |
| trauma-backend | `apps/med-trauma/backend/requirements.txt` | 8111 |
| mas-backend | `apps/med-mas/requirements.txt` | 8112 |

#### C1. 离线 pip（有网机构建）

先统一并锁定后端 Python 版本（建议三后端均采用 `python:3.11-slim`，最终以联调结果为准）。wheel 与 Python ABI、操作系统和 CPU 架构绑定；例如 cp311 wheel 不能直接安装到 cp310，ARM wheel 也不能用于 amd64。

现有 requirements 多数使用版本范围，不能直接作为可复现发布锁。每个后端应先在 linux/amd64 + 目标 Python 版本中生成独立的精确锁文件（如 `requirements.docker.lock.txt`），锁定直接和传递依赖，再按锁文件下载 wheel。正式发布不得在不同时间直接解析 `>=` 范围。

```bash
# 示例：必须在 linux/amd64 + Python 3.11 环境下载
mkdir -p docker/wheels
python3.11 -m pip download \
  --only-binary=:all: \
  --dest docker/wheels \
  -r apps/med-trauma/backend/requirements.docker.lock.txt
# 对 dialogue / med-mas 同样执行（注意冲突与体积）
```

Dockerfile 内：

```dockerfile
RUN pip install --no-index --find-links=/wheels -r requirements.txt
```

**注意**：

- 下载 wheel 的 Python 主/次版本必须与 Docker 基础镜像一致，并在镜像标签中固定，不使用浮动的 `python:latest`。  
- 基础镜像至少固定完整版本标签；正式发布建议同时记录镜像 digest。锁文件、基础镜像 digest 和最终镜像 digest 均写入 `VERSION`/manifest。  
- wheel 必须为 linux/amd64 可用版本；重点检查 `lxml`、`av`、`pymupdf`、`openslide-bin`、`psycopg[binary]` 等包含原生代码的依赖。若 `--only-binary=:all:` 无法解析，必须在有网构建机提前构建 amd64 wheel，不能留到无网目标机编译。  
- 三个后端依赖可能要求同一包的不同版本；推荐每个后端使用独立 wheel 目录或分别构建镜像，不要强行合并成一个未经验证的依赖集合。  
- dialogue 的 `requirements.txt` 若含 **vllm / torch** 且体积巨大：本次应用容器 **不跑本地 vLLM**，应使用 **精简 requirements**（仅 FastAPI、openai 客户端、业务依赖），避免把 GPU 推理栈打进应用镜像。  
- 这是仓库改动点：**为 Docker 增加 `requirements.docker.txt`（或类似）**，与实验室全量依赖分离。  
- med-mas：关闭 RAG 后，避免强制依赖不可用的 RAG 服务；启动时不得因 RAG 未连通而崩溃。

#### C2. 适配检查

- 容器 **无需** `--gpus` 即可启动监听。  
- `/docs` 或 `/healthz` 返回正常。  
- 一次真实 chat/analyze 请求能打到宿主机 27B。

---

### 阶段 D — Nginx 反代（生产）

**目标**：一个 nginx 容器托管三套静态资源并反代三后端。

参考现网 [`deploy/nginx/med-integration-301.conf`](nginx/med-integration-301.conf)，改为 Compose 服务名：

```text
upstream dialogue_be { server dialogue-backend:8110; }
upstream trauma_be   { server trauma-backend:8111; }
upstream mas_be      { server mas-backend:8112; }
```

静态根示例：

```text
/dialogue/     → /usr/share/nginx/html/dialogue/
/med-trauma/   → /usr/share/nginx/html/med-trauma/
/med-mas/      → /usr/share/nginx/html/med-mas/
```

保留：

- `/` → 302 `/dialogue/`  
- `/war_trauma/`、`/data/` 到 trauma 静态资源的兼容 rewrite。当前 trauma 的案例图片与 mock 数据仍使用根路径，**这是必配项，不是可选项**。
- 根路径 `/logo.png`、`/logo_g9_med.png`、`/logo_g9.png` 的兼容处理；至少保证 trauma `index.html` 的 `/logo_g9.png` 可访问。  
- `client_max_body_size`（上传影像，建议 ≥ 100m）  
- 长超时（流式：`proxy_read_timeout` ≥ 600s）

**适配检查**：只暴露宿主机一个端口（如 `80` 或 `4080`）；后端端口可不映射到宿主机。

---

### 阶段 E — Compose 编排

**目标**：`docker compose -f docker/docker-compose.offline.yml up -d` 即可起全栈应用。

建议服务：

| Service | 说明 |
|---------|------|
| `nginx` | 对外入口 |
| `dialogue-backend` | |
| `trauma-backend` | |
| `mas-backend` | `RAG_ENABLED=0` |
| （可选）不设 frontend 容器 | 静态文件 bake 进 nginx 镜像 |

必配：

```yaml
extra_hosts:
  - "host.docker.internal:host-gateway"
```

**不要**再依赖 `host.docker.internal` 指向未定义的 trauma 服务（当前骨架问题）。

#### E1. 持久化卷（必须）

容器镜像是可替换的，业务数据不能只写在容器可写层。当前至少需要持久化：

| 服务 | 数据 | 容器内建议路径 | 对应配置 |
|------|------|----------------|----------|
| dialogue-backend | 对话历史 SQLite、运行日志 | `/app/data/dialogue/` | `DB_FILE=/app/data/dialogue/chat_history.db`；`RUNTIME_LOG_DIR=/app/data/dialogue/runtime_logs` |
| mas-backend | 病例目录、上传文件、报告 SQLite | `/app/data/med-mas/` | `APP_DATA_ROOT=/app/data/med-mas`；`APP_UPLOADS_DIR=/app/data/med-mas/uploads`；`APP_DB_PATH=/app/data/med-mas/med-mas.db` |

Compose 可使用命名卷或明确的宿主机目录，例如：

```yaml
services:
  dialogue-backend:
    volumes:
      - dialogue-data:/app/data/dialogue
  mas-backend:
    volumes:
      - med-mas-data:/app/data/med-mas

volumes:
  dialogue-data:
  med-mas-data:
```

要求：

- 首次启动前确认容器运行用户对挂载目录有读写权限。  
- `docker compose down` 不使用 `-v`，升级镜像前先备份两个卷。  
- SQLite 备份应在停止对应后端后复制，或使用 SQLite 在线备份方式，避免只复制主文件而遗漏 WAL。  
- med-trauma 当前案例模板属于静态构建资源；若以后增加服务端上传/数据库，再单独增加持久化卷。

#### E2. med-mas 状态存储取舍（本次使用 MemorySaver）

med-mas 的 LangGraph checkpointer 会按 PostgreSQL → Redis → MemorySaver 回退。本次不部署 PostgreSQL/Redis，因此明确采用 MemorySaver：

- Compose 显式设置 `STORAGE_POSTGRES_DSN=`、`STORAGE_REDIS_URL=`，避免后端尝试连接默认的 `127.0.0.1:6379` 后才回退。  
- `mas-backend` 固定 `--workers 1`；MemorySaver 是进程内状态，多 worker 之间不共享。  
- 病例、上传文件和最终报告仍由上述 SQLite/目录卷持久化；仅 LangGraph 执行中的 checkpoint、暂停会话和人工审批上下文会在容器重启后丢失。  
- 若后续要求断点续跑、人工审批恢复或多 worker 横向扩展，必须把 Redis 或 PostgreSQL 纳入 Compose，再取消本约束。

#### E3. 健康检查

Compose 按真实端点配置，不使用笼统的同一路径：

| 服务 | 容器内检查 | 说明 |
|------|------------|------|
| nginx | `GET /dialogue/` | 静态入口可访问 |
| dialogue-backend | `GET /models` | 后端启动且单模型配置已加载；不代表外部 vLLM 一定可推理 |
| trauma-backend | `GET /health` | 现有轻量健康端点 |
| mas-backend | `GET /healthz` | 同时可观察 checkpointer 后端 |

健康检查设置合理的 `interval`、`timeout`、`retries`、`start_period`。镜像必须包含检查命令所需的 `curl`/`wget`，或使用 Python 标准库探测，不能引用镜像中不存在的工具。

外部 vLLM 不属于 Compose，不能只靠 `depends_on` 判断。`preflight.sh` 必须在启动应用前从宿主机和至少一个应用容器网络环境检查 `/v1/models`，并验证返回的 model id。应用容器可先启动但业务验收不得在 vLLM 不可用时判定成功。

#### E4. 适配检查

- 目标机仅安装 Docker Engine（+ compose 插件）；**不要求** miniconda、本机 Node。  
- 重启宿主机后 `restart: unless-stopped` 可恢复应用栈（vLLM 需单独 systemd/脚本拉起）。
- 重建应用容器后，dialogue 历史、med-mas 病例/上传/报告仍存在；med-mas 日志确认 checkpointer 使用 `memory` 且只运行一个 worker。

#### E5. 日志、安全与资源边界

- Docker 日志启用轮转（如 `json-file` 的 `max-size` / `max-file`）；dialogue 持久化运行日志也需定期清理，避免占满系统盘。  
- 对外只映射 Nginx 端口。三个后端端口不映射宿主机；vLLM 只监听 docker 网桥可达地址或通过防火墙限制为本机/可信内网。  
- `.env` 权限建议 `0600`，不得写入镜像或提交真实 API key。若跨不可信网络访问，需在 Nginx 前增加 TLS 与认证；当前应用 CORS 较宽，不能把后端端口直接暴露公网。  
- 根据目标机内存和磁盘设置容器资源边界与告警；模型权重、上传病例、SQLite、应用日志和 Docker 日志应分开核算空间。

---

### 阶段 F — 有网机构建与导出

```bash
# 在 amd64 有网机构建（示例）
cd med-integration-301
docker compose -f docker/docker-compose.offline.yml build --pull

docker save -o offline-bundle/images/med-integration-301-images.tar \
  $(docker compose -f docker/docker-compose.offline.yml config --images)

# 生成 VERSION / manifest 后，对交付包内全部普通文件计算校验值
find offline-bundle -type f ! -name checksums.sha256 -print0 \
  | sort -z | xargs -0 sha256sum > offline-bundle/checksums.sha256
```

介质：硬盘 / U 盘拷贝整个 `offline-bundle/`。

**适配检查**：

- `docker image inspect` 中 `Architecture` = `amd64`。  
- 在干净的 amd64 测试机仅使用 `offline-bundle/` 完成一次导入、启动、停止、备份和恢复；不能借用源码目录、PyPI/npm 或本机构建缓存。  
- `sha256sum -c checksums.sha256` 全部通过；镜像实际 digest 与 `VERSION` 一致。

---

### 阶段 G — 目标机导入与启动

#### G1. 宿主机准备

在制作离线包前先记录目标机清单：Linux 发行版/版本、内核、glibc、CPU 架构、GPU 型号与数量、NVIDIA 驱动版本、Docker/Compose 版本、磁盘挂载点。驱动、CUDA/PyTorch、vLLM 和量化格式必须形成经实机验证的兼容矩阵，不能只根据“4090”推断可用。

1. 安装与目标 OS/内核匹配的 NVIDIA 驱动，并确认 `nvidia-smi`。  
2. 用提前下载的 deb/rpm 包安装固定版本 Docker Engine + Compose；若 vLLM 采用容器方式，再安装匹配的 NVIDIA Container Toolkit。  
3. **单独部署 vLLM + 27B 权重（不进入应用 Compose）**，并在交付前二选一固定方式：  
   - **独立 vLLM 容器（推荐隔离）**：有网机构建/拉取后 `docker save` 为 `vllm-runtime-image.tar`，目标机 `docker load`；权重以只读 volume 挂载，GPU 由 NVIDIA runtime 提供。  
   - **宿主机 Python 环境**：交付固定 Python、PyTorch、vLLM 及全部传递依赖的 linux/amd64 wheelhouse/离线环境包；目标机禁止再执行联网 pip。  
4. 27B 权重要求：  
   - 单张 4090 无法直接承载 27B FP16/BF16；必须准备 vLLM 当前版本支持且实机验证的量化权重，或使用多卡方案。  
   - 权重目录必须同时包含 tokenizer、processor、config、generation config、chat template 和所需自定义代码；使用绝对本地路径，确认运行时不会访问 Hugging Face/公网。  
   - 为所有模型文件生成 SHA256；启动前校验，防止大文件拷贝损坏。  
5. vLLM 运行约定：  
   - `--served-model-name` 与 dialogue 的 `DIALOGUE_MODEL_ID`、trauma 的 `VLLM_G9V_MODEL`、med-mas 的 `LLM_MODEL_NAME` **完全一致**。  
   - 监听地址至少应允许 Docker 网桥访问，同时通过防火墙避免对非可信网络开放。  
   - 固定量化参数、`max-model-len`、GPU memory utilization、并发上限等启动参数，提供 systemd 单元或独立容器的自动重启策略与日志轮转。  
6. 确认 `curl http://127.0.0.1:<port>/v1/models` 在宿主机成功，并继续执行下述模型能力验收。

#### G1.1 27B 模型能力契约（必须实测）

该项目需要的是多模态 OpenAI 兼容模型，不是任意可生成文本的 27B。上线前至少验证：

- `/v1/models` 和 `/v1/chat/completions` 契约正确。  
- 普通文本、base64 data URL 的单图/多图输入均可完成；trauma/dialogue/med-mas 的真实样例可识别。  
- SSE 流式输出正常，中途长推理不会被 vLLM 或 Nginx 超时中断。  
- med-mas 使用的 `response_format={"type":"json_object"}` / `json_schema` 能被当前 vLLM/模型支持；若不支持，必须显式关闭该能力并完整验证业务降级解析。  
- `chat_template_kwargs.enable_thinking` 等额外参数可接受或有明确兼容策略，不因未知参数返回 4xx。  
- 在目标量化、上下文长度和并发设置下完成显存压力测试，记录首 token 延迟、总耗时、峰值显存和 OOM 边界。

#### G2. 导入应用栈

```bash
docker load -i med-integration-301-images.tar
cd offline-bundle/deploy
cp ../env/.env.offline.example .env
# 编辑 .env：填本机 vLLM 地址与 27B model id，确认 RAG_ENABLED=0
chmod 600 .env
./preflight.sh
docker compose -f docker-compose.offline.yml --env-file .env up -d
```

#### G3. 验收清单

| # | 检查项 | 期望 |
|---|--------|------|
| 1 | 打开 `http://<host>:<gw>/dialogue/` | 页面正常 |
| 2 | `/med-trauma/`、`/med-mas/` | 可打开，侧栏互跳 |
| 3 | dialogue 发起对话 | 返回 27B 流式/非流式结果 |
| 4 | trauma 选案例 → 分析 | 调用本机模型成功 |
| 5 | med-mas 主流程 | 不因 RAG 缺失失败 |
| 6 | 容器内 curl vLLM | 通 |
| 7 | 断外网 | 服务仍可用（不访问公网） |
| 8 | 无 3D/M3D | 不出现硬依赖报错；稳定版入口隐藏 |
| 9 | `GET /v1/models` | 返回的 id 与三后端配置逐字一致 |
| 10 | trauma 案例图片、mock 数据、logo | `/war_trauma/`、`/data/`、根路径 logo 均无 404 |
| 11 | dialogue RAG | 深度搜索/RAG 入口隐藏，请求不触发检索 |
| 12 | 27B 多模态契约 | 文本、单图、多图、流式、JSON 结构化输出均通过 |
| 13 | 重启恢复 | 重启宿主机后 vLLM 与应用栈自动恢复；持久化数据仍存在 |
| 14 | 离线验证 | 临时阻断公网后页面、推理、上传与报告流程仍正常 |
| 15 | 日志与磁盘 | 日志轮转生效，无持续增长的错误重试或联网请求 |

#### G4. 升级、回滚与恢复

每次发布使用不可变版本标签（如 Git commit/发布日期），禁止只依赖 `latest`。至少保留当前和上一版本镜像：

1. 验证新交付包校验值和 `VERSION`。  
2. 停止写入或进入维护窗口，执行 `backup.sh` 备份持久化卷与当前 `.env`/Compose。  
3. `docker load` 新镜像，执行 `preflight.sh` 后升级。  
4. 运行 G3 验收；失败时切回上一版 Compose/镜像标签并恢复备份。  
5. 至少做一次真实恢复演练，确认 SQLite、上传文件和报告可恢复，而不是只确认“备份文件存在”。

---

## 5. 需要对仓库做的改动清单（实施时按此开任务）

### 5.1 必须改

1. **新增生产 Compose**：如 `docker/docker-compose.offline.yml`（或重写 `docker-compose.yml` 并保留旧文件为 `docker-compose.dev.yml`）。  
2. **多阶段 Dockerfile**：  
   - `docker/Dockerfile.nginx`（含三前端 dist）  
   - `docker/Dockerfile.dialogue-backend`  
   - `docker/Dockerfile.trauma-backend`  
   - `docker/Dockerfile.mas-backend`  
3. **dialogue 单模型 + 精简后端依赖**：单个外部模型注册已完成；仍需增加 `requirements.docker.txt`，去掉本机 vllm/torch 重依赖。  
4. **Nginx 生产配置**：`docker/nginx.offline.conf`。  
5. **`.env.offline.example`**：27B、本机 API、关 RAG、无实验室 IP；三后端 model id 与 `--served-model-name` 一致。  
6. **代码/配置去硬编码**：默认 LLM URL 改为空或占位，强制从 env 读取。  
7. **med-mas**：确保 `RAG_ENABLED=0` 可完整跑通主路径。  
8. **dialogue 前端**：生产构建默认 `VITE_STABLE_DEMO=true`。  
9. **持久化卷**：dialogue SQLite/日志和 med-mas 病例/上传/报告必须挂载到独立卷，并提供备份/恢复说明。  
10. **med-mas 运行约束**：本次显式使用 MemorySaver，固定单 worker；不尝试连接未部署的 Redis/PostgreSQL。  
11. **Python/wheel 版本锁定**：三后端固定 Python 主/次版本，生成独立精确 lock，离线 wheel 与 linux/amd64 ABI 完全匹配。  
12. **健康检查与预检**：按 dialogue `/models`、trauma `/health`、mas `/healthz` 配置；增加外部 vLLM 多模态 preflight。  
13. **推理栈离线包**：固定 vLLM 容器或宿主机环境方案、兼容矩阵、完整权重清单、启动/自恢复方式。  
14. **离线导出脚本**：如 `docker/export-offline-bundle.sh`（build + save + manifest + 全量 checksum）。  
15. **精简交付目录**：Compose、env、启停/状态/预检/备份/恢复脚本齐全，目标机不依赖源码仓库。  
16. **升级回滚说明**：不可变镜像标签、卷备份、上一版本保留与恢复演练。  
17. **导入说明**：本文档阶段 G + 精简 `README` 链接。

### 5.2 明确不要改坏的

- 前端 `base` 路径（`/dialogue/` 等）——与网关约定一致。  
- 现有根目录 `start-*.sh` 实验室流程可保留，但 **标注仅用于有网开发机**，离线目标机以 Docker 为准。  
- 不要把 `/local_data`、`/home/huojianfan` 写进容器镜像。

### 5.3 「路径要不要改成全局路径？」

| 场景 | 做法 |
|------|------|
| 容器内代码与静态资源 | **相对路径 + Vite base + API 前缀**，不要改成宿主机绝对路径 |
| 模型权重 | **只在宿主机 vLLM** 使用绝对路径；应用只配 URL |
| 配置 | **环境变量**；一份 `.env` 按目标机填写 |
| 跨容器访问 | Docker **服务名**（`trauma-backend`）而非 `127.0.0.1`（在容器内 127.0.0.1 是容器自己） |

---

## 6. 目标服务器适配检查表（每次发版前过一遍）

### 6.1 硬件 / OS

- [ ] x86_64：`uname -m` → `x86_64`  
- [ ] NVIDIA 驱动可识别 4090：`nvidia-smi`  
- [ ] 磁盘：镜像 + 日志足够（应用镜像通常数 GB～十余 GB；**权重另计**，27B 另占空间）  
- [ ] 内存：应用栈适中；vLLM 27B 显存/内存按模型量化方案单独核算  
- [ ] 27B 权重格式已经过 4090 实机验证：单卡须使用可被当前 vLLM 版本支持的量化方案；若仍超 24GB，则必须调整量化、上下文/并发参数或改用多卡  

### 6.2 Docker

- [ ] Docker / Compose 已离线安装  
- [ ] 已 `docker load`，`docker images` 可见全部服务镜像  
- [ ] 镜像架构 amd64  
- [ ] 三后端 Python 主/次版本已锁定；原生 wheel 与镜像的 Python ABI、linux/amd64 匹配  
- [ ] Python 精确 lock、基础镜像 digest、最终镜像 digest 已记录到 VERSION/manifest  
- [ ] 四个服务使用各自真实健康端点，外部 vLLM preflight 通过  
- [ ] 运行时 **无** pull 失败  

### 6.3 网络与安全

- [ ] 无外网仍可访问页面与推理  
- [ ] 容器可达宿主机 vLLM  
- [ ] 不必要的端口未对公网暴露  
- [ ] `.env` 权限受限；真实密钥未写入镜像/仓库；Docker 和应用日志已启用轮转  

### 6.4 功能

- [ ] 三前端 + 三 API 路径  
- [ ] LLM 为 27B  
- [ ] dialogue / trauma / med-mas 的 model id 均与 vLLM `--served-model-name` 一致  
- [ ] RAG 关闭且无报错阻断  
- [ ] dialogue 构建未启用 `VITE_ENABLE_RAG_DEMO`，RAG/深度搜索入口隐藏  
- [ ] 无 M3D 硬依赖  
- [ ] trauma 的 `/war_trauma/`、`/data/`、根路径 logo 静态资源无 404  
- [ ] 重建容器后 dialogue 历史和 med-mas 病例/上传/报告仍存在  
- [ ] med-mas 使用 MemorySaver 且只有一个 worker；已接受执行中 checkpoint 重启丢失的限制  
- [ ] 27B 已通过文本、单图、多图、流式、JSON 结构化输出和目标并发压力测试  
- [ ] 仅使用精简交付目录完成启动；宿主机重启、备份恢复和上一版本回滚均已演练  

---

## 7. 风险与对策

| 风险 | 对策 |
|------|------|
| dialogue requirements 含 vllm，镜像过大或构建失败 | 使用 `requirements.docker.txt` 精简 |
| 离线 wheel 与 Python/架构不匹配 | 固定 Python 主/次版本，在 linux/amd64 环境下载或构建 wheel，并在目标镜像内执行完整离线安装测试 |
| requirements 使用范围导致重复构建结果漂移 | 每个后端生成独立精确 lock，记录基础/最终镜像 digest |
| 目标机无网但 vLLM/模型仍尝试在线下载 | 交付完整 vLLM 运行环境与模型目录，设置本地路径并在断网环境预演 |
| 27B 只能文本推理或不支持 JSON/额外参数 | 在打包前执行多模态、SSE、response_format 和真实业务样例契约测试 |
| dialogue 误触发本地 vLLM spawn | 已收敛为单个外部模型且 `VLLM_MODEL_SPECS={}`；Compose 不再提供本地模型规格 |
| 单张 4090 无法加载 27B FP16/BF16 | 使用 vLLM 支持且实机验证的量化权重；否则采用多卡，并压测上下文长度与并发 |
| 三后端 model id 与 vLLM 不一致 | `.env` 三组 model id 统一取自 `/v1/models`，并与 `--served-model-name` 对照验收 |
| 容器访问不到宿主机 vLLM | `host-gateway` / 网桥 IP；检查防火墙与监听地址 |
| 前端 API 指到错误 host | 统一相对路径 `/api/...`，由 Nginx 反代 |
| trauma 案例图片/mock 数据/logo 404 | Nginx 强制保留 `/war_trauma/`、`/data/`、根路径 logo 兼容规则 |
| med-mas 启动检查 RAG 失败 | 关 RAG 开关 + 代码路径允许跳过 |
| 容器重建后历史、上传和报告丢失 | dialogue 与 med-mas 数据目录使用独立持久化卷；升级前备份，禁止无意执行 `down -v` |
| med-mas MemorySaver 多进程状态不一致或重启丢 checkpoint | 固定单 worker；明确接受临时 checkpoint 不持久化，需要恢复能力时再部署 Redis/PostgreSQL |
| dialogue 意外启用 RAG | 构建时不设置 `VITE_ENABLE_RAG_DEMO=true`；后端 `enable_rag` 保持默认 `false` |
| 在 ARM 笔记本构建导致目标机无法运行 | 强制 `--platform=linux/amd64` |
| 健康检查路径错误导致服务误判失败 | 按服务使用 `/models`、`/health`、`/healthz`，并为外部 vLLM 单独做 preflight |
| 流式超时 | Nginx `proxy_read_timeout` / `proxy_buffering off` |
| 上传大图失败 | `client_max_body_size` |
| Docker/应用日志耗尽磁盘 | 配置日志轮转、容量监控和清理策略 |
| 新版本失败且无法回滚 | 使用不可变标签，升级前备份卷并保留上一版 Compose/镜像，定期恢复演练 |

---

## 8. 建议的任务执行顺序（给后续迭代用）

```text
T1  写 docker/.env.offline.example + 写入三后端真实 env 名和同一 model id 约束
T2  dialogue 单模型外部端点（已完成）+ requirements.docker.txt（待完成，去本机 vLLM）
T3  确认 med-mas RAG_ENABLED=0 + MemorySaver 单 worker 行为
T4  三前端 Dockerfile build 阶段 + STABLE_DEMO
T5  三后端 Dockerfile + 精确 Python lock + amd64 wheels 离线安装
T6  nginx.offline.conf + 静态资源嵌入 + trauma 根路径资源兼容规则
T7  docker-compose.offline.yml + 精确 healthcheck + 持久化卷联调
T8  固定外部 vLLM 离线方式 + 27B 多模态契约/显存压力测试
T9  编写 start/stop/status/preflight/backup/restore 运维脚本
T10 export-offline-bundle.sh + VERSION/manifest + 全量 checksum
T11 干净 amd64 机器断网演练：load → preflight → up → 重启 → 备份/恢复 → 回滚
T12 更新 README 入口链接；标注旧 start-*.sh 仅开发机
```

每完成一项，在本文件或任务板勾选，并补一句「目标机适配结果」。

---

## 9. 相关现有文档

| 文档 | 关系 |
|------|------|
| [README.md](../README.md) | 当前有网开发机启停；完成后应链到本文 |
| [部署SOP.md](部署SOP.md) | 旧主机/tmux 流程；与 Docker 离线并行，勿混用 |
| [模型切换指南.md](模型切换指南.md) | dialogue 模型名切换；目标机改为 27B env |
| [AGENTS.md](../AGENTS.md) | Agent 协作；Docker 细节以本文为准 |

---

## 10. 术语速查

| 术语 | 含义 |
|------|------|
| 应用栈 | dialogue + trauma + mas 前后端 + Nginx |
| 推理栈 | 宿主机 vLLM + 27B 权重 |
| 有网构建机 | 负责 build/save 的 amd64 机器 |
| 目标机 | 无网 x86 4090 服务器 |
| air-gap | 运行时不访问公网 |

---

**维护说明**：实施过程中若调整 Compose 文件名、端口或 env 名，请同步更新本文 §1、§4、§5、§8，避免文档与仓库脱节。
