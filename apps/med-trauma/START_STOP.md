# med-trauma 启动与停止指南

项目目录：`/local_data/huojianfan/med-integration-301/apps/med-trauma`

| 服务 | 默认端口 | 访问地址 |
|------|----------|----------|
| 前端（Vite） | `5180` | http://localhost:5180/med-trauma/ |
| 后端（FastAPI） | `8080` | http://127.0.0.1:8080/docs |
| 前端 API 代理 | `/api` → `8080` | http://localhost:5180/api/... |

局域网访问示例：`http://<本机IP>:5180/med-trauma/`

---

## 首次准备（只需做一次）

```bash
cd /local_data/huojianfan/med-integration-301/apps/med-trauma

# 前端依赖
npm ci
# 或：npm install

# 后端依赖（推荐 venv）
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd ..
```

确认 `backend/.env` 存在（没有则从 `.env.example` 复制）。演示默认：

- 配置 `VLLM_G9V_*` 模型相关环境变量
- `API_PORT=8080`

---

## 启动

开两个终端，分别启动后端和前端：

```bash
cd /local_data/huojianfan/med-integration-301/apps/med-trauma

# 终端 1：后端
./start-backend.sh

# 终端 2：前端
./start-dev.sh
```

启动成功后：

- 后端日志类似：`Uvicorn running on http://0.0.0.0:8080`
- 前端日志类似：`Local: http://localhost:5180/med-trauma/`
- 健康检查：`curl http://127.0.0.1:8080/health`  
  期望返回含 `"ok":true`、`"engine":"sqlite"`

修改 `backend/.env` 里的 `API_PORT` 后，务必同步改 `vite.config.js` 里 `proxy['/api'].target`，并重启前端。

---

## 停止

### 方式 A：前台终端停止（推荐）

在运行 `./start-backend.sh` 或 `./start-dev.sh` 的终端按：

```text
Ctrl + C
```

### 方式 B：按端口杀进程

```bash
# 停后端（8080）
fuser -k 8080/tcp

# 停前端（5180）
fuser -k 5180/tcp
```

或：

```bash
lsof -ti :8080 | xargs -r kill
lsof -ti :5180 | xargs -r kill
```

若进程未退出，可再强制结束：

```bash
lsof -ti :8080 | xargs -r kill -9
lsof -ti :5180 | xargs -r kill -9
```

---

## 端口冲突时

先查占用：

```bash
ss -tlnp | grep -E ':8080|:5180'
lsof -nP -iTCP:8080 -sTCP:LISTEN
lsof -nP -iTCP:5180 -sTCP:LISTEN
```

- **后端端口**：改 `backend/.env` 的 `API_PORT`，并同步 `vite.config.js` 代理目标
- **前端端口**：改 `start-dev.sh` / `package.json` 里的 `5180`，或以终端打印的 `Local` 地址为准

说明：本机 `18080` 可能被其他服务占用，本项目默认使用 `8080`。

---

## 常见注意

1. macOS 迁到 Linux 后必须重装 `node_modules`，不要直接拷贝。
2. 路径为项目相对路径，一般无需改成本机绝对路径。
3. G9-V-Med 依赖内网 vLLM，地址见 `backend/.env` 的 `VLLM_G9V_BASE_URL`。
4. Node 建议 `20.19+` 或 `22.12+`；略低版本有时仍能跑，但可能看到 Vite 版本警告。
5. `./start-backend.sh` 会优先使用 `backend/.venv`；没有 venv 时会回退到系统 Python。
