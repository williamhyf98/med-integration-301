# 部署 SOP（med-integration-301 / dialogue）

## 目录要点

- 后端：`apps/dialogue/backend/`（入口 `serve_vllm.py`）
- 前端：`apps/dialogue/frontend/`
- 脚本：`apps/dialogue/scripts/`（评测/灌库，非日常启动）
- 文档：`apps/dialogue/docs/`（dialogue 专属说明与素材）
- 启停脚本：`shared/deploy-scripts/`（仓库根目录 `start.sh` / `stop.sh` 为快捷入口）

## 本地启动（推荐：远程 122B，不占本机 GPU 加载）

```bash
cd /local_data/huojianfan/med-integration-301
bash start.sh
```

默认：

- 模型：`Qwen3.5-122B-A10B-stage3-16k-ckpt212`
- API：`http://10.31.112.47:8000/v1`
- 前端：`http://<host>:5173`
- 后端：`http://<host>:8000/docs`
- tmux：`med-display-backend`

## 停止

```bash
cd /local_data/huojianfan/med-integration-301
bash stop.sh
```

## 健康检查

```bash
curl -s http://127.0.0.1:8000/models | python3 -m json.tool | head
curl -s http://127.0.0.1:5173/api/models | python3 -m json.tool | head
```

## Docker（骨架）

见 `docker/`：`Dockerfile`、`docker-compose.yml`、`nginx.conf`、`.env.301.example`。当前为占位配置，正式容器化前需按目标机 CUDA/vLLM 环境补齐。
