# war-trauma-demo Linux 迁移包（方案 B）

## 包含
- 前后端源码、启动脚本
- 当前演示：public/data/compare_eval_demo10 + 引用的 /war_trauma/eval 影像
- Prompt 模板：`backend/prompt_builder.py`（G9 eval 阶段骨架 + PLAIN）
- 换数弹药：0709to建帆
- 未包含：node_modules、dist、wound_stage_840、旧 compare / Rubric 评测链路

## Linux 启动
```bash
# 1) 前端依赖
npm ci
# 或 npm install

# 2) 后端依赖（建议 venv）
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# 编辑 .env：API Key、VLLM 地址、端口等
cd ..

# 3) 启动（两个终端）
./start-backend.sh   # 默认 API: http://127.0.0.1:8080/docs（API_PORT 见 backend/.env）
./start-dev.sh       # 默认前端: http://localhost:5180 （/api 代理到后端 8080）

# 停止：在对应终端 Ctrl+C，或按端口 kill：
#   fuser -k 8080/tcp    # 后端
#   fuser -k 5180/tcp    # 前端
```

## 注意
- macOS 的 node_modules 未打包，必须在 Linux 重装
- G9-V-Med 依赖内网 / 远程 vLLM（.env 中 `VLLM_G9V_BASE_URL`）
- 当前前端索引指向 compare_eval_demo10（救治研判演示案例；已精简为 4 个场景）
