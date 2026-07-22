# med-integration-301 优化变更日志

> 记录时间：2026-04-14  
> 对应目标：统一后端入口，并落实 `OPTIMIZATION_REPORT.md` 中的短期优化项 `2 / 3 / 4`

---

## 本次已完成

### 1. 后端入口统一

- 将 `serve_vllm.py` 明确为 Demo 的唯一正式后端入口
- `serve.py` 保留为 HuggingFace 直连备用入口，并在文件头与文档中标明用途
- `README.md` 默认启动方式、部署方式、依赖安装方式已全部切换到 `serve_vllm.py`
- `deploy_demo.sh` 不再手工拉多套本地 vLLM，而是改为启动 `serve_vllm.py` 统一托管默认模型

### 2. 补充 requirements.txt

- 新增项目根目录 `requirements.txt`
- 覆盖默认运行链路所需依赖：
  - `fastapi`
  - `uvicorn`
  - `python-multipart`
  - `openai`
  - `Pillow`
  - `vllm`
- 同时保留 `serve.py` 备用路径所需依赖：
  - `torch`
  - `transformers`
  - `qwen-vl-utils`

### 3. vLLM 日志输出与退出清理

- `serve_vllm.py` 现在会将托管 vLLM 子进程的 `stdout/stderr` 写入 `runtime_logs/vllm/*.log`
- `/vllm/status` 会返回当前 `vllm_log_path`
- 增加 `atexit` 清理，确保 Python 进程退出时尝试停止托管的 vLLM
- 增加应用 `shutdown` 钩子，在服务关闭时重复执行幂等清理
- 默认启动模型的预热逻辑迁移到应用 `startup` 钩子，避免只在 `python serve_vllm.py` 场景下生效

### 4. SQLite WAL 优化

- 将 `DB_FILE` 从依赖工作目录的相对路径改为基于项目目录的稳定路径
- 新增统一数据库连接函数 `_db_connect()`
- 每个连接默认设置：
  - `PRAGMA journal_mode=WAL`
  - `PRAGMA busy_timeout=5000`
  - `PRAGMA synchronous=NORMAL`
- 会话查询、历史读取、聊天写入、重命名、删除等路径均已改为统一连接封装

### 5. 部署脚本与文档同步

- `deploy_demo.sh` 现在只保留 `backend` / `frontend` 两个 tmux 窗口
- 脚本中补充：
  - `VLLM_LOG_DIR`
  - `VLLM_GPUS`
  - `VLLM_LINGSHU_GPUS`
  - `SQLITE_BUSY_TIMEOUT_MS`
- 脚本验证项新增：
  - `/vllm/status`
  - 最新 vLLM 日志文件路径

---

## 本次涉及文件

- `serve_vllm.py`
- `serve.py`
- `README.md`
- `deploy_demo.sh`
- `requirements.txt`

---

## 备注

- 本次没有处理认证鉴权、限流、图片存储迁移等后续项
- `session_context` 与数据库双份状态的问题仍存在，后续建议继续推进“以 DB 为主”或“启动时重建上下文”的方案
- 前端 `App.jsx` 单文件过大的结构性问题本次未动，只同步了默认后端入口相关文档
