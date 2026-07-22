# med-integration-301

医学多模态集成仓（301）。当前已落地 **dialogue** 对话助手；`zcs` / `med-mas` 为占位目录。

## 项目结构

```text
med-integration-301/
├── README.md
├── start.sh / stop.sh          # 快捷启停 → shared/deploy-scripts/
├── docker/
│   ├── Dockerfile
│   ├── docker-compose.yml
│   ├── nginx.conf
│   ├── entrypoint.sh
│   └── .env.301.example
├── apps/
│   ├── dialogue/
│   │   ├── frontend/           # React + Vite
│   │   ├── backend/            # FastAPI serve_vllm.py
│   │   ├── scripts/            # 评测/灌库（非日常启动）
│   │   ├── docs/               # dialogue 专属文档与素材
│   │   ├── requirements.txt
│   │   └── package.json
│   ├── zcs/                    # 占位
│   └── med-mas/                # 占位
├── shared/
│   ├── ui-theme/
│   └── deploy-scripts/
└── docs/
    ├── 部署SOP.md
    ├── 模型切换指南.md
    └── API对接文档.md
```

## 快速启动

默认调用远程模型 `Qwen3.5-122B-A10B-stage3-16k-ckpt212`（`http://10.31.112.47:8000/v1`），不在本机加载权重。

```bash
cd /local_data/huojianfan/med-integration-301
bash start.sh
```

- 前端：http://\<host\>:5173
- 后端文档：http://\<host\>:8000/docs

```bash
bash stop.sh
```

详见 `docs/部署SOP.md`、`docs/模型切换指南.md`、`docs/API对接文档.md`。
