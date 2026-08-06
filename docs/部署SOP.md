# 部署 SOP（med-integration-301）

## 目录要点

- 对话后端：`apps/dialogue/backend/`（入口 `serve_vllm.py`）
- 对话前端：`apps/dialogue/frontend/`
- 战创伤：`apps/med-trauma/{frontend,backend}`（旁路，端口 5141/8111）
- 脚本：`apps/dialogue/scripts/`（评测/灌库，非日常启动）
- 文档：`apps/dialogue/docs/`（dialogue 专属说明与素材）
- 启停脚本：`shared/deploy-scripts/`（仓库根目录 `start.sh` / `stop.sh` 等为快捷入口）

## 本地启动（推荐：远程 122B，不占本机 GPU 加载）

```bash
cd /local_data/huojianfan/med-integration-301
bash start.sh
```

默认：

- 模型：`Qwen3.5-122B-A10B-stage3-16k-ckpt212`
- API：`http://10.31.112.47:8000/v1`
- 前端：`http://<host>:5140/dialogue/`
- 后端：`http://<host>:8110/docs`
- tmux：`med-display-backend`

## 战创伤演示（旁路双栈）

与 dialogue **进程隔离**，互不影响。侧栏「战创伤演示」跳转到独立前端（网关下 `/med-trauma/`，直连默认 `http://<host>:5141/med-trauma/`）。

```bash
bash start-med-trauma.sh
# 或：START_MED_TRAUMA=1 bash start.sh
```

| 服务 | 端口 | 说明 |
|------|------|------|
| trauma 前端 | 5141 | Vite base=`/med-trauma/`；经网关或直连 |
| trauma 后端 | 8111 | FastAPI `/analyze/stream`、`/models` |
| dialogue 前端 | 5140 | 菜单跳转，不嵌入 trauma React |
| dialogue 后端 | 8110 | 对话 + 战创伤 RAG |

配置文件：`apps/med-trauma/backend/.env`（`VLLM_G9V_BASE_URL` / `VLLM_G9V_MODEL` 等）。  
前端跳转 URL：环境变量 `VITE_WAR_TRAUMA_APP_URL`（未设置时：网关端口用 `/med-trauma/`，否则用当前 host 的 `:5141/med-trauma/`）。

深链 `?view=war-trauma` 同样跳转到 trauma 前端，不再打开 dialogue 内旧演示页。

## 战创伤 RAG（dialogue）

在对话前端「系统配置」打开 **RAG 模式**。后端通过 `WAR_TRAUMA_*` 环境变量加载语料/向量并调用 embedding 服务；默认 `WAR_TRAUMA_MIN_SCORE=0.75`。详见根目录 `.env.example` 与 `apps/dialogue/backend/war_trauma_rag.py`。

## 停止

```bash
cd /local_data/huojianfan/med-integration-301
bash stop.sh                 # 默认停 dialogue + med-trauma
bash stop-med-trauma.sh      # 仅 med-trauma
SKIP_MED_TRAUMA_STOP=1 bash stop.sh
```

## 健康检查

```bash
curl -s http://127.0.0.1:8000/models | python3 -m json.tool | head
curl -s http://127.0.0.1:5173/api/models | python3 -m json.tool | head
curl -s http://127.0.0.1:8080/health
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5180/med-trauma/
```

## Docker（骨架）

见 `docker/`：`Dockerfile`、`docker-compose.yml`、`nginx.conf`、`.env.301.example`。当前为占位配置，正式容器化前需按目标机 CUDA/vLLM 环境补齐。


## 统一入口（对外只暴露 :80）

配置：`deploy/nginx/med-integration-301.conf`（系统 Nginx）或 `bash start-gateway.sh`（Node 等价网关）。

内部 upstream：dialogue FE/BE `5173/8000`，med-trauma FE/BE `5180/8080`。

前端 `base`：`/dialogue/`、`/med-trauma/`；API：`/api/dialogue`、`/api/med-trauma`。  
根路径 `/` 重定向到 `/dialogue/`（对话助手为默认入口）。

若绑定 80 无权限：`GATEWAY_PORT=4080 bash start-gateway.sh`，或用 sudo 跑 Nginx/网关。
