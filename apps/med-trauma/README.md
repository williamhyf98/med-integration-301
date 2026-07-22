# War Trauma Demo

War Trauma Demo 是一个面向战创伤救治场景的多模态分析演示系统。系统提供分级救治研判、医学影像输入、流式模型分析以及历史处置记录等功能。

> 本项目用于演示和评测，不应替代专业医务人员的诊断、分诊或治疗决策。

## 主要功能

- 按伤点、野战分类场、重伤救治机构等阶段组织救治研判流程
- 输入伤情描述及创伤照片、X 光、CT、心电图等多模态资料
- 连接 OpenAI 兼容的 vLLM 服务（G9-V-Med）进行流式分析
- 页面内历史处置记录（会话内存，刷新后清空）
- 内置演示案例与评测数据

## 技术栈

- 前端：React 19、Vite 7、React Markdown
- 后端：Python、FastAPI、Uvicorn、Pydantic

## 项目结构

```text
war-trauma-demo/
├── backend/             # FastAPI 接口、模型调用、评分和数据持久化
├── public/              # 演示图片、案例和评测数据
├── scripts/             # 数据构建与基准测试脚本
├── src/                 # React 页面、组件、Hooks 和业务逻辑
├── tests/               # JavaScript 与 Python 测试
├── start-backend.sh     # macOS/Linux 后端启动脚本
├── start-dev.sh         # macOS/Linux 前端启动脚本
└── vite.config.js       # Vite 开发服务器与 API 代理
```

## 环境要求

- Git
- Node.js 20.19+（建议使用当前 Node.js LTS）
- Python 3.10+
## 下载项目

```bash
git clone https://github.com/williamhyf98/war-trauma-demo.git
cd war-trauma-demo
```

也可以在 GitHub 仓库页面选择 **Code > Download ZIP**，解压后进入项目目录。

## 配置环境变量

仓库中的 `backend/.env` 是不含凭据的配置模板。首次运行前请打开该文件并补充实际配置。不要把填写了真实密钥的文件再次提交到公开仓库。

关键字段如下：

| 字段 | 是否必填 | 说明 |
| --- | --- | --- |
| `DEMO_TOKEN` | 否 | 为空时关闭 Demo Token 校验；设置后前端 `VITE_DEMO_TOKEN` 应使用相同值 |
| `VLLM_G9V_BASE_URL` | 是 | G9-V-Med 所用 vLLM 的 OpenAI 兼容接口地址 |
| `VLLM_G9V_API_KEY` | 取决于本地服务 | 无需鉴权时可填 `EMPTY` 或按服务要求填写 |
| `VLLM_G9V_MODEL` | 是 | vLLM 实际加载的模型 id（前端仍显示为 G9-V-Med） |
| `VLLM_G9V_ENABLE_THINKING` | 否 | Qwen3.x thinking 开关；演示默认 `0` |

### 设置前端 Demo Token（可选）

只有在 `backend/.env` 中设置了 `DEMO_TOKEN` 时才需要执行。请在项目根目录新建 `.env.local`：

```dotenv
VITE_DEMO_TOKEN=与_backend/.env_中的_DEMO_TOKEN_保持一致
```

## macOS 部署与启动

安装依赖：

```bash
npm ci
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r backend/requirements.txt
```

启动后端（终端 1）：

```bash
source .venv/bin/activate
./start-backend.sh
```

启动前端（终端 2）：

```bash
./start-dev.sh
```

如果脚本没有执行权限，可先执行：

```bash
chmod +x start-backend.sh start-dev.sh
```

## Linux 部署与启动

以下示例适用于 Debian/Ubuntu；其他发行版请安装对应的 Node.js 20.19+、Python 3.10+ 和 venv 软件包。

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip
npm ci
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r backend/requirements.txt
```

分别打开两个终端启动服务：

```bash
# 终端 1：后端
source .venv/bin/activate
./start-backend.sh
```

```bash
# 终端 2：前端
./start-dev.sh
```

生产或远程服务器部署时，请通过反向代理提供 HTTPS，并限制后端、数据库和模型服务的网络访问范围。Vite 开发服务器不应直接作为生产 Web 服务器使用。

## Windows 部署与启动

安装 Git、Node.js LTS 和 Python 3.10+。安装 Python 时勾选 **Add Python to PATH**。在 PowerShell 中进入项目目录后执行：

```powershell
npm ci
py -3 -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend\requirements.txt
```

启动后端（PowerShell 窗口 1）：

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
Set-Location backend
python -m uvicorn main:app --host 0.0.0.0 --port 18080 --reload
```

启动前端（PowerShell 窗口 2）：

```powershell
npm run dev
```

Windows 不直接运行项目中的 `.sh` 文件；使用上述 PowerShell 命令即可。也可以在 Git Bash 或 WSL 中使用 macOS/Linux 的启动方式。

## 访问地址

- 前端：<http://localhost:5180/>
- 后端健康检查：<http://127.0.0.1:18080/health>
- FastAPI 接口文档：<http://127.0.0.1:18080/docs>

Vite 会把浏览器发往 `/api` 的请求代理到 `http://127.0.0.1:18080`。停止服务时，在对应终端按 `Ctrl+C`。

## 构建前端

```bash
npm run build
npm run preview
```

构建结果位于 `dist/`。`npm run preview` 仅用于本地检查构建结果。

## 运行测试

前端业务逻辑测试：

```bash
node --test tests/*.test.mjs
```

后端测试：

```bash
source .venv/bin/activate        # Windows 使用 .\.venv\Scripts\Activate.ps1
python -m pip install pytest
python -m pytest -q
```

## 常见问题

### 前端能打开，但分析请求失败

检查后端是否运行、`/health` 是否可访问，以及 `VLLM_G9V_BASE_URL`、`VLLM_G9V_MODEL` 是否正确且 vLLM 服务可访问。

### 返回 `401 Invalid demo token`

确保 `backend/.env` 的 `DEMO_TOKEN` 与根目录 `.env.local` 的 `VITE_DEMO_TOKEN` 完全一致，然后重启前后端。若不需要鉴权，可将后端字段留空并删除前端字段。

### 端口被占用

后端端口由 `backend/.env` 的 `API_PORT` 控制。若修改后端端口，还需要同步修改 `vite.config.js` 的代理目标。前端端口在 `package.json` 中默认为 `5180`。

## 仓库发布说明（维护者）

本仓库发布内容来源于 `war-trauma-demo-linux.tar.gz` 的解压文件，但不提交压缩包本身、本地数据库、上传文件、依赖目录或构建缓存。归档中最大单文件约 62.2 MB，低于 GitHub 命令行推送的 100 MB 单文件限制；由于超过 50 MB，GitHub 可能显示大文件警告。

完整的首次发布命令见交付说明。执行 `git commit` 前必须使用 `git status` 和 `git diff --cached` 检查暂存内容，确认没有真实密钥、病例数据库或上传文件。

## License

当前项目未声明开源许可证。未经项目所有者明确授权，不应假定拥有复制、修改或再分发权；若计划公开开源，请在发布前补充合适的 `LICENSE` 文件。
