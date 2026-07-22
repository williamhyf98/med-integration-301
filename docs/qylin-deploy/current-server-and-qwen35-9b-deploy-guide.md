# 当前服务器信息与 Qwen3.5-9B 新部署教程

## 1. 本文目的

这份文档分两部分：

1. 记录当前这台服务器的客观信息，方便后续判断它适不适合作为部署模板。
2. 给出一套可带到另一台服务器执行的部署方案，用于新搭建一个前端，并部署一个 `Qwen3.5-9B` 模型作为后端服务。

这份文档默认面向两种目标机器：

- 路线 A：标准 `NVIDIA + CUDA + vLLM` 机器。这个是推荐路线。
- 路线 B：非 `NVIDIA` 机器，例如 `ARM64 + Iluvatar` 一类国产加速卡机器。这个要根据厂商栈单独适配，不能直接套 `vLLM` 教程。

---

## 2. 当前这台服务器的实际信息

以下信息来自本机实时检查。

### 2.1 基础系统信息

- 主机名：`kylin-pc`
- 当前用户：`root`
- 操作系统：`Kylin V10 SP1`
- `PRETTY_NAME`：`Kylin V10 SP1`
- 内核：`Linux 5.4.18-85-generic`
- 架构：`aarch64`
- 发行版类型：`debian-like`

### 2.2 CPU 与内存

- CPU 型号：`Phytium D2000/8 E8C`
- CPU 核心数：`8`
- CPU 线程数：`8`
- CPU 最大频率：约 `2300 MHz`
- 内存总量：约 `31 GiB`
- 当前检查时可用内存：约 `25 GiB`
- Swap：约 `511 MiB`

### 2.3 磁盘情况

- 根分区 `/`：约 `2.0T`，已用约 `240G`
- `/data`：约 `951G`，已用约 `364G`
- `/home/kylin/Data-d`：约 `3.7T`，已用约 `89M`
- 结论：磁盘空间整体比较充足，足够放前端代码、后端代码和一个 `9B` 量级模型目录。

### 2.4 网络信息

- `hostname -I` 输出：
  - `192.168.0.201`
  - `128.128.0.1`
  - `172.17.0.1`
  - `172.18.0.1`
  - `240e:404:1a10:c66f:572b:db21:7d68:c09a`

说明：

- `192.168.0.201` 看起来是这台机器当前最像局域网可访问地址的 IP。
- `172.17.0.1` 和 `172.18.0.1` 更像 Docker 网桥地址。

### 2.5 Python、Node、Docker

- Python 路径：`/home/kylin/miniconda3/bin/python3`
- Python 版本：`3.13.13`
- pip 版本：`26.0.1`
- Node：`v20.20.2`
- npm：`10.8.2`
- Docker 可执行文件：`/usr/bin/docker`
- Docker 客户端版本：`20.10.7`
- `docker compose` 插件当前不可用

补充说明：

- 从当前会话检查结果看，`docker` 命令存在，但当前会话里无法稳定访问 Docker daemon。
- 这不代表机器上完全没有 Docker 服务，只代表“当前这个执行上下文里，不能把 Docker 当成一定可用”。
- 如果去另一台机器部署，应该重新单独检查 `docker ps`、`docker info`、`systemctl status docker`。

### 2.6 加速器与 GPU 结论

这是最重要的一点。

- 当前机器没有 `nvidia-smi`
- 也没有看到标准的 `NVIDIA CUDA` 环境痕迹
- 但存在这些设备节点：

```bash
/dev/iluvatar0
/dev/mixer
```

同时，这台机器上存在一套已经编译好的 `InfiniLM` 运行时产物：

```bash
/home/kylin/zhangyue/InfiniLM/python/infinilm/lib
```

里面已有：

- `_infinilm.cpython-310-aarch64-linux-gnu.so`
- `libinfinicore.so`
- `libinfiniccl.so`
- `libinfinirt.so`

结论：

- 这台机器不是标准的 `NVIDIA + CUDA + x86_64` 推理服务器。
- 它更像一台 `ARM64 + Iluvatar` 的国产加速栈机器。
- 因此，这台机器不适合作为“原样复刻 `vLLM + CUDA`”的模板机。

### 2.7 当前正在运行的本地服务

当前这台机器上，至少可以确认有以下服务在运行：

1. 本地模型服务：

```bash
curl http://127.0.0.1:18000/health
```

返回：

```json
{"status":"healthy"}
```

模型列表：

```bash
curl http://127.0.0.1:18000/v1/models
```

返回模型：

- `9g_8b_thinking_llama`

2. 一个推理后端：

```bash
curl http://127.0.0.1:8010/infer-api/health
```

返回：

```json
{"status":"ok"}
```

3. 一个前端开发服务：

- `http://127.0.0.1:5173` 有响应

### 2.8 当前机器对本次任务的意义

如果你的目标是：

- 在另一台服务器上
- 新搭一个前端
- 新部署一个 `Qwen3.5-9B`
- 让它作为后端服务提供 API

那么这台机器的作用主要是：

1. 让你知道当前机器不是标准 `vLLM` 模板机。
2. 让你知道如果目标服务器是 `NVIDIA` 机器，建议直接走标准 `vLLM` 路线。
3. 让你知道如果目标服务器是类似当前这台机器的 `Iluvatar/ARM64` 机器，就必须走厂商推理栈，而不是强行照抄 `vLLM`。

---

## 3. 去另一台服务器之前，先让 Cursor 做环境审计

到另一台服务器后，先让 Cursor 执行下面这些命令，先判断应该走哪条路线。

```bash
hostname
uname -a
cat /etc/os-release
arch
lscpu
free -h
df -h
hostname -I
python3 --version
pip3 --version
node -v
npm -v
docker --version
docker info
nvidia-smi
ss -ltnp
```

### 3.1 如何根据结果选路线

#### 走路线 A：`NVIDIA + vLLM`

满足以下条件时，优先走路线 A：

- `nvidia-smi` 正常
- 有可用的 `NVIDIA GPU`
- 最好是 `x86_64`
- 目标就是标准 OpenAI 兼容模型服务

#### 走路线 B：厂商栈适配

满足以下条件时，不要直接走 `vLLM`：

- 没有 `nvidia-smi`
- 是 `aarch64`
- 有 `Iluvatar`、`Ascend`、`Hygon`、`Cambricon` 等厂商设备
- 厂商提供的是专有推理引擎或兼容 CUDA 的自定义栈

#### 不建议直接部署 `9B`

如果目标机器：

- 没有 GPU
- 只有 CPU
- 或显存非常小

那不建议直接上 `Qwen3.5-9B` 在线服务。应改成：

- 更小模型
- 量化模型
- 或远程模型服务

---

## 4. 推荐目标架构

如果另一台服务器是标准 `NVIDIA` 机器，推荐按这个结构来部署：

```text
Browser
  -> Nginx :80 / :443
    -> Frontend 静态页面
    -> /api/* 反代到 FastAPI backend
      -> FastAPI backend :8010
        -> vLLM :8000
          -> Qwen3.5-9B
```

这样做的好处：

- 前端不直接暴露模型服务
- 后端可以统一处理鉴权、日志、限流、提示词封装
- 后续换模型或换推理引擎时，前端改动最小

---

## 5. 路线 A：另一台服务器是 NVIDIA 机器时的详细教程

这部分是推荐主教程。

### 5.1 资源建议

`Qwen3.5-9B` 的具体占用与模型格式有关，下面是粗略建议：

- 原始 BF16/FP16：
  - 建议至少 `24GB` 以上显存
  - 更稳妥是 `40GB` 或更高
- 量化版本（AWQ/GPTQ）：
  - 显存要求更低
  - 但需要确认你拿到的量化模型是否适配 `vLLM`

建议：

- 如果目标机器是 `A800`、`4090 24G`、`A10 24G`、`A100` 一类，优先尝试标准 `vLLM`
- 如果显存偏小，先降低并发、缩短上下文长度，必要时再考虑量化

### 5.2 目录规划

在目标机器上建议这样组织：

```bash
mkdir -p /srv/medical/{model,backend,frontend,logs}
mkdir -p /srv/medical/frontend/src
```

目录说明：

- `/srv/medical/model`：模型目录
- `/srv/medical/backend`：FastAPI 后端
- `/srv/medical/frontend`：前端项目
- `/srv/medical/logs`：运行日志

### 5.3 准备模型

把 `Qwen3.5-9B` 放到：

```bash
/srv/medical/model/Qwen3.5-9B
```

先确认模型目录完整：

```bash
ls /srv/medical/model/Qwen3.5-9B
```

至少应该看到类似文件：

- `config.json`
- `tokenizer_config.json`
- `tokenizer.json` 或 `tokenizer.model`
- `generation_config.json`
- 权重文件，例如：
  - `model-*.safetensors`
  - 或 `model.safetensors.index.json`

再检查模型类型：

```bash
python3 - <<'EOF'
import json
cfg = json.load(open("/srv/medical/model/Qwen3.5-9B/config.json", "r", encoding="utf-8"))
print("model_type =", cfg.get("model_type"))
print("architectures =", cfg.get("architectures"))
EOF
```

### 5.4 创建 Python 环境并安装 vLLM

```bash
python3 -m venv /srv/medical/.venv
source /srv/medical/.venv/bin/activate
pip install -U pip setuptools wheel
pip install -U vllm transformers fastapi uvicorn openai httpx
```

如果另一台服务器使用 conda，也可以改成 conda 环境，但核心思路不变。

### 5.5 启动 vLLM

先用前台方式启动，便于第一轮排错：

```bash
source /srv/medical/.venv/bin/activate
vllm serve /srv/medical/model/Qwen3.5-9B \
  --host 127.0.0.1 \
  --port 8000 \
  --served-model-name qwen35-9b \
  --dtype auto \
  --gpu-memory-utilization 0.90 \
  --max-model-len 32768
```

如果报某些模型自定义代码相关错误，可以补试：

```bash
--trust-remote-code
```

如果显存不足，可以优先尝试：

- 调低 `--max-model-len`
- 降低并发
- 改用量化模型

### 5.6 验证 vLLM 是否正常

新开一个终端：

```bash
curl -s http://127.0.0.1:8000/v1/models
```

预期应能看到：

- `qwen35-9b`

再测一次对话接口：

```bash
curl -s http://127.0.0.1:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen35-9b",
    "messages": [
      {"role": "user", "content": "请用一句话介绍你自己"}
    ],
    "max_tokens": 128,
    "temperature": 0.7
  }'
```

如果这一步失败，先不要继续做前端，先把模型服务排通。

### 5.7 新建后端服务

推荐使用一个很薄的 FastAPI 后端，专门做以下几件事：

- 暴露健康检查接口
- 暴露模型列表接口
- 暴露聊天接口
- 以后可扩展鉴权、日志、审计、Prompt 模板

#### 5.7.1 先创建后端目录

```bash
mkdir -p /srv/medical/backend
cd /srv/medical/backend
```

#### 5.7.2 创建 `requirements.txt`

```text
fastapi
uvicorn
openai
httpx
python-dotenv
```

#### 5.7.3 创建 `.env`

```bash
OPENAI_BASE_URL=http://127.0.0.1:8000/v1
OPENAI_API_KEY=EMPTY
OPENAI_MODEL=qwen35-9b
BACKEND_HOST=127.0.0.1
BACKEND_PORT=8010
```

#### 5.7.4 创建 `app.py`

```python
import os
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from openai import OpenAI

load_dotenv()

MODEL = os.getenv("OPENAI_MODEL", "qwen35-9b")
BASE_URL = os.getenv("OPENAI_BASE_URL", "http://127.0.0.1:8000/v1")
API_KEY = os.getenv("OPENAI_API_KEY", "EMPTY")

client = OpenAI(api_key=API_KEY, base_url=BASE_URL)

app = FastAPI(title="medical-qwen-backend", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str
    system_prompt: str | None = None
    temperature: float = 0.7
    max_tokens: int = 512


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/models")
def models() -> dict[str, Any]:
    try:
        data = client.models.list()
        return data.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/chat")
def chat(body: ChatRequest) -> dict[str, Any]:
    messages: list[dict[str, str]] = []
    if body.system_prompt:
        messages.append({"role": "system", "content": body.system_prompt})
    messages.append({"role": "user", "content": body.message})

    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            temperature=body.temperature,
            max_tokens=body.max_tokens,
        )
        content = resp.choices[0].message.content if resp.choices else ""
        return {
            "model": MODEL,
            "content": content or "",
            "raw": resp.model_dump(),
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
```

#### 5.7.5 安装依赖并启动后端

```bash
source /srv/medical/.venv/bin/activate
cd /srv/medical/backend
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8010
```

#### 5.7.6 验证后端

```bash
curl -s http://127.0.0.1:8010/api/health

curl -s http://127.0.0.1:8010/api/models

curl -s http://127.0.0.1:8010/api/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "请用三句话介绍医学影像 AI 的应用场景",
    "temperature": 0.7,
    "max_tokens": 256
  }'
```

### 5.8 新建前端

下面用 `React + Vite + TypeScript` 做一个最小可用前端。

#### 5.8.1 初始化前端项目

```bash
cd /srv/medical
npm create vite@latest frontend -- --template react-ts
cd /srv/medical/frontend
npm install
```

#### 5.8.2 创建前端环境变量

新建 `.env.production`：

```bash
VITE_API_BASE=/api
```

开发时也可创建 `.env.development`：

```bash
VITE_API_BASE=http://127.0.0.1:8010/api
```

#### 5.8.3 替换 `src/App.tsx`

```tsx
import { useState } from "react";

const API_BASE = import.meta.env.VITE_API_BASE || "/api";

export default function App() {
  const [message, setMessage] = useState("");
  const [reply, setReply] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function onSubmit() {
    if (!message.trim()) return;
    setLoading(true);
    setError("");
    setReply("");
    try {
      const res = await fetch(`${API_BASE}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message,
          system_prompt: "你是一个医疗场景下的中文智能助手。",
          temperature: 0.7,
          max_tokens: 512,
        }),
      });
      const text = await res.text();
      if (!res.ok) throw new Error(text);
      const data = JSON.parse(text);
      setReply(data.content || "");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div style={{ maxWidth: 960, margin: "40px auto", fontFamily: "sans-serif", padding: 16 }}>
      <h1>Medical AI Demo</h1>
      <p>前端调用自建后端，再由后端调用本地 Qwen3.5-9B 服务。</p>

      <textarea
        value={message}
        onChange={(e) => setMessage(e.target.value)}
        placeholder="请输入你的问题"
        rows={8}
        style={{ width: "100%", padding: 12, fontSize: 16 }}
      />

      <div style={{ marginTop: 12 }}>
        <button onClick={onSubmit} disabled={loading} style={{ padding: "10px 18px", fontSize: 16 }}>
          {loading ? "生成中..." : "发送"}
        </button>
      </div>

      {error ? (
        <pre style={{ marginTop: 16, color: "crimson", whiteSpace: "pre-wrap" }}>{error}</pre>
      ) : null}

      {reply ? (
        <pre style={{ marginTop: 16, whiteSpace: "pre-wrap", background: "#f6f8fa", padding: 16 }}>
          {reply}
        </pre>
      ) : null}
    </div>
  );
}
```

#### 5.8.4 本地开发启动

```bash
cd /srv/medical/frontend
npm run dev -- --host 0.0.0.0 --port 5173
```

浏览器访问：

```text
http://<服务器IP>:5173
```

#### 5.8.5 打包

```bash
cd /srv/medical/frontend
npm run build
```

打包结果默认在：

```bash
/srv/medical/frontend/dist
```

### 5.9 配置 Nginx

如果目标机器要正式对外提供页面，建议用 Nginx 托管静态页面并反代后端。

#### 5.9.1 安装 Nginx

```bash
apt update
apt install -y nginx
```

#### 5.9.2 创建站点配置

例如：

```bash
/etc/nginx/sites-available/medical.conf
```

内容如下：

```nginx
server {
    listen 80;
    server_name _;

    root /srv/medical/frontend/dist;
    index index.html;

    location / {
        try_files $uri $uri/ /index.html;
    }

    location /api/ {
        proxy_pass http://127.0.0.1:8010/api/;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

启用：

```bash
ln -sf /etc/nginx/sites-available/medical.conf /etc/nginx/sites-enabled/medical.conf
nginx -t
systemctl restart nginx
```

### 5.10 配置 systemd 常驻服务

这是非常推荐做的，否则重启机器后服务全没了。

#### 5.10.1 vLLM service

创建：

```bash
/etc/systemd/system/vllm-qwen35.service
```

内容：

```ini
[Unit]
Description=vLLM Qwen3.5-9B Service
After=network.target

[Service]
Type=simple
WorkingDirectory=/srv/medical
ExecStart=/srv/medical/.venv/bin/vllm serve /srv/medical/model/Qwen3.5-9B --host 127.0.0.1 --port 8000 --served-model-name qwen35-9b --dtype auto --gpu-memory-utilization 0.90 --max-model-len 32768
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

#### 5.10.2 backend service

创建：

```bash
/etc/systemd/system/medical-backend.service
```

内容：

```ini
[Unit]
Description=Medical FastAPI Backend
After=network.target vllm-qwen35.service

[Service]
Type=simple
WorkingDirectory=/srv/medical/backend
EnvironmentFile=/srv/medical/backend/.env
ExecStart=/srv/medical/.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8010
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

#### 5.10.3 启用服务

```bash
systemctl daemon-reload
systemctl enable vllm-qwen35.service
systemctl enable medical-backend.service
systemctl start vllm-qwen35.service
systemctl start medical-backend.service

systemctl status vllm-qwen35.service
systemctl status medical-backend.service
```

### 5.11 最终验收清单

到这里为止，应该逐项检查：

1. 模型服务正常：

```bash
curl -s http://127.0.0.1:8000/v1/models
```

2. 后端健康检查正常：

```bash
curl -s http://127.0.0.1:8010/api/health
```

3. 后端聊天接口正常：

```bash
curl -s http://127.0.0.1:8010/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"你好，请做个自我介绍"}'
```

4. 前端页面可打开：

```text
http://<服务器IP>/
```

5. 前端可正常拿到回复

---

## 6. 路线 B：如果另一台服务器不是 NVIDIA，而是类似当前这台机器

如果另一台服务器和当前机器类似，也就是：

- `aarch64`
- 没有 `nvidia-smi`
- 有 `Iluvatar` 或其他国产加速器

那么不要直接把第 5 节原样执行。

### 6.1 原因

因为当前这台机器已经说明了一个事实：

- 它不是标准 `CUDA + vLLM` 推理机
- 它走的是厂商自己的推理运行时

所以在这种机器上，建议采用以下思路：

1. 模型服务层：
   - 使用厂商推理引擎
   - 或使用当前机器上已有的 `InfiniLM` 这类运行时
2. 业务后端层：
   - 仍然可以使用上面第 5 节给出的 FastAPI 后端
3. 前端层：
   - 仍然可以使用上面第 5 节给出的 React + Vite 前端

也就是说：

- 前端基本可以复用
- 后端代理也可以复用
- 变的只是“模型服务怎么启动”

### 6.2 当前这台机器可参考的厂商文档

当前机器上已经存在这两份参考材料：

- `/home/kylin/zhangyue/iluvatar_deploy.md`
- `/home/kylin/zhangyue/iluvatar_perf.md`

如果另一台服务器也是同类 `Iluvatar` 机器，可以参考它们。

### 6.3 如果要在类似当前机器的环境上尝试 Qwen3.5-9B

先确认模型兼容性：

```bash
python3 - <<'EOF'
import json
cfg = json.load(open("/path/to/Qwen3.5-9B/config.json", "r", encoding="utf-8"))
print("model_type =", cfg.get("model_type"))
print("architectures =", cfg.get("architectures"))
EOF
```

再检查 tokenizer 是否带 chat template：

```bash
python3 - <<'EOF'
import json
cfg = json.load(open("/path/to/Qwen3.5-9B/tokenizer_config.json", "r", encoding="utf-8"))
print("has_chat_template =", "chat_template" in cfg)
EOF
```

如果没有，而模型目录里有 `chat_template.jinja`，就需要注入。

### 6.4 适配原则

如果目标机器是厂商栈，建议把任务拆开：

1. 先单独把模型服务跑通
2. 确认它能提供 OpenAI 兼容接口
3. 再把第 5 节里的 FastAPI backend 指向它
4. 最后再接前端

不要同时排三层问题，否则最难定位。

---

## 7. 让另一台服务器上的 Cursor 怎么帮你

你到另一台机器后，可以直接把下面这段话发给 Cursor：

```text
请先阅读这份文档：
/path/to/current-server-and-qwen35-9b-deploy-guide.md

我的目标是：
1. 新建一个前端
2. 部署一个 Qwen3.5-9B 模型作为后端服务
3. 如果本机是 NVIDIA 机器，优先走 vLLM 路线
4. 如果本机不是 NVIDIA 机器，请先做环境审计，不要直接照搬 vLLM

请先执行环境检查命令，输出结论：
- 这是 NVIDIA/vLLM 路线，还是厂商栈路线
- 显存和资源是否足够
- 然后按文档一步一步实现
```

这能让另一台服务器上的 Cursor 少走很多弯路。

---

## 8. 常见问题与排错建议

### 8.1 `vllm serve` 启动时报显存不足

优先尝试：

- 降低 `--max-model-len`
- 降低并发
- 改量化模型
- 换更大显存的卡

### 8.2 `curl /v1/models` 正常，但前端没响应

重点检查：

- 后端 `8010` 是否正常
- 前端的 `VITE_API_BASE` 是否配置正确
- Nginx 是否把 `/api/` 正确代理到 `8010`

### 8.3 前端打开报跨域

开发环境：

- 前端直接连 `8010` 时，要检查 CORS

生产环境：

- 尽量通过 Nginx 统一走同域 `/api/`

### 8.4 模型服务能启动，但聊天接口报模板错误

重点检查：

- `tokenizer_config.json` 里是否有 `chat_template`

### 8.5 当前机器为什么不适合直接拿来当 `vLLM` 模板

因为当前机器是：

- `aarch64`
- `Phytium`
- `Iluvatar` 厂商栈

而不是：

- `x86_64`
- `NVIDIA GPU`
- `CUDA + vLLM`

---

## 9. 最后结论

对你这次任务，建议这样理解：

1. 当前这台机器主要用于“认清环境差异”，不是理想的 `vLLM` 模板机。
2. 如果另一台服务器是 `NVIDIA` 机器，优先走第 5 节的 `vLLM + FastAPI + React + Nginx` 路线。
3. 如果另一台服务器和当前机器一样是 `Iluvatar/ARM64` 路线，就把第 5 节中的前端和后端复用，只替换模型服务层为厂商推理栈。
4. 部署时一定按这个顺序来：

- 先模型服务
- 再后端代理
- 最后前端

只要这个顺序不乱，定位问题会容易很多。
