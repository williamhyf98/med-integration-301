# InfiniLM 推理服务启动指南（本机）

本指南面向 `kylin@host:/home/kylin/zhangyue` 这台机器，前提是 InfiniLM 已经编译完毕、模型已准备好，只关注「怎么把镜像拉起来、把服务跑起来」。

机器上的现有目录布局：

```
/home/kylin/zhangyue/
├── InfiniLM/                      # 编译好的源码树
│   └── python/infinilm/lib/        # 编译产物：libinfinicore.so / libinfinirt.so /
│                                   # libinfiniccl.so / _infinilm.cpython-310-aarch64-linux-gnu.so
├── model/
│   └── 9g_8b_thinking_llama/      # 16G，chat_template 已注入到 tokenizer_config.json
└── iluvatar_perf.md / iluvatar_deploy.md
```

GPU：Iluvatar MR-V100（`/dev/iluvatar0`）；镜像：`corex:4.1.3`。

## 1. 前置检查

```bash
# 设备节点
ls /dev/iluvatar0 /dev/mixer

# 镜像就绪
docker images | grep "corex.*4.1.3"

# 编译产物存在
ls /home/kylin/zhangyue/InfiniLM/python/infinilm/lib/
# 应看到 _infinilm.cpython-310-aarch64-linux-gnu.so / libinfinicore.so 等 4 个 .so
```

如果 `.so` 缺失或要重编译，参考 `iluvatar_deploy_build.md`（建议另写一份构建文档），本指南假定它们已存在。

## 2. 启动服务容器

```bash
# 已有同名容器先清掉
docker rm -f infinilm-server 2>/dev/null

docker run -d \
  --name infinilm-server \
  --device=/dev/iluvatar0 --device=/dev/mixer \
  -v /home/kylin/zhangyue/InfiniLM:/workspace/InfiniLM \
  -v /home/kylin/zhangyue/model:/workspace/model:ro \
  -p 18000:8000 \
  -w /workspace/InfiniLM \
  corex:4.1.3 \
  sleep infinity
```

要点：

* `--device=/dev/iluvatar0` + `--device=/dev/mixer`：透传 Iluvatar GPU。
* `-v .../InfiniLM:/workspace/InfiniLM`：挂可写（运行时会写日志/缓存）。
* `-v .../model:/workspace/model:ro`：模型只读挂载。
* `-p 18000:8000`：容器内 8000 → 主机 18000。要换端口改这里。
* `sleep infinity`：让容器保持运行，后续用 `docker exec` 启动 server。

## 3. 安装运行时 Python 依赖（每次新建容器需要做一次）

镜像里没有 fastapi/transformers 等 Python 包，需要装一次。镜像默认 pip 源是 aliyun 的子集，缺很多包，**改用清华源**：

```bash
docker exec infinilm-server bash -lc '
  pip install -i https://pypi.tuna.tsinghua.edu.cn/simple --no-build-isolation \
    janus transformers safetensors sentencepiece fastapi uvicorn

  # 注册 InfiniLM 包（PEP 660 editable，纯注册不重编）
  pip install --no-build-isolation -e .

  # 自检
  python3 -c "import infinilm, infinicore, fastapi, uvicorn; print(\"deps OK\")"
'
```

`--no-build-isolation` 是必须的：PEP 517 默认沙箱要重新拉 setuptools/pybind11，aliyun 镜像没有。

> **可选优化**：如果你不想每次新建容器都重装一遍，做完上面这步后执行
> `docker commit infinilm-server corex:4.1.3-infinilm`
> 之后 §2 把 `corex:4.1.3` 替换成 `corex:4.1.3-infinilm`，§3 可整段跳过。

## 4. 启动推理服务

```bash
docker exec -d infinilm-server bash -lc '
  cd /workspace/InfiniLM
  python3 python/infinilm/server/inference_server.py \
    --device=iluvatar --backend=cpp --tp=1 \
    --model=/workspace/model/9g_8b_thinking_llama \
    --max-new-tokens=128 --max-batch-size=4 \
    --enable-paged-attn \
    --host=0.0.0.0 --port=8000 \
    > /tmp/server.log 2>&1
'
```

参数说明：

| 参数 | 含义 |
|---|---|
| `--device=iluvatar` | 走 Iluvatar 后端 |
| `--backend=cpp` | 用编译好的 C++ 引擎 |
| `--tp=1` | 单卡 |
| `--enable-paged-attn` | 开 paged attention（推理 decode 比 default 快 ~34%）|
| `--max-batch-size=4` | server 端最大并发批量 |
| `--max-new-tokens=128` | 默认每请求最大生成长度（请求里可覆盖）|
| `--host/--port` | 容器内监听地址；主机端口由 §2 的 `-p` 决定 |

**关于 `--enable-graph`**（默认不开，**生产建议不开**）

直接加 `--enable-graph` 会产生乱码——iluvatar 的 ixblas 在单块 GEMM 输出维度 `> ~65k` 时切到 capture-不友好的算法（lm_head 的 vocab 投影 152064 命中此路径）。仓库已加入 workaround：把大输出 GEMM 沿 vocab 维拆成多块小 GEMM，每块独立 contiguous buffer。开启方式：

```bash
docker exec infinilm-server bash -lc '
  cd /workspace/InfiniLM
  INFINILM_LINEAR_CHUNK_OUT=32768 \
  python3 python/infinilm/server/inference_server.py \
    --device=iluvatar --backend=cpp --tp=1 \
    --model=/workspace/model/9g_8b_thinking_llama \
    --enable-paged-attn --enable-graph \
    --max-new-tokens=128 --max-batch-size=4 \
    --host=0.0.0.0 --port=8000 \
    > /tmp/server.log 2>&1
'
```

实测单卡 batch=1 decode：26.86 vs 不开 graph 26.85 tok/s（**+0.3%，测量噪音范围**）。原因：iluvatar batch=1 的 ITL = 37 ms，kernel launch overhead 占比小，graph 节省的绝对时间已接近上限。**生产路径不建议为了 +0.3% 引入这条非标 chunk 路径的额外维护成本**；只在以下场景才值得开启：

* 多卡 NCCL allreduce launch 占比高
* 大 batch 场景（batch ≥ 8）
* 后续 ixblas 修好大 output_dim 算法，可以直接 `--enable-graph` 不再需要 chunk env

权重加载约 14 秒，等服务就绪：

```bash
until curl -s --max-time 2 http://127.0.0.1:18000/health >/dev/null; do sleep 2; done
echo "server ready"
```

## 5. 验证 API

```bash
BASE=http://127.0.0.1:18000

# 健康
curl -s $BASE/health
# 期望: {"status":"healthy"}

# 模型列表
curl -s $BASE/v1/models | python3 -m json.tool

# 同步 chat
curl -s -X POST $BASE/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model":"9g_8b_thinking_llama",
    "messages":[{"role":"user","content":"用一句话介绍你自己"}],
    "max_tokens":80,
    "temperature":0.7,
    "stream":false
  }' | python3 -m json.tool

# 流式
curl -sN -X POST $BASE/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"9g_8b_thinking_llama","messages":[{"role":"user","content":"数到5"}],"max_tokens":40,"stream":true}'
```

## 6. 日常运维

### 查日志
```bash
docker exec infinilm-server tail -f /tmp/server.log
```

### 重启 server（保留容器、保留已装依赖）
```bash
docker exec infinilm-server pkill -f inference_server.py
# 再执行 §4 的 docker exec -d ... 命令
```

### 重启容器（如机器重启过）
```bash
docker start infinilm-server      # 容器恢复，但已装的 pip 依赖也保留
# 然后跳到 §4 直接启 server
```

### 看 GPU 占用
```bash
docker exec infinilm-server ixsmi
```

### 进容器手动调试
```bash
docker exec -it infinilm-server bash
```

### 停掉服务（保留容器）
```bash
docker exec infinilm-server pkill -f inference_server.py
```

### 全清掉
```bash
docker rm -f infinilm-server
```

## 7. 部署新模型时的注意事项

* 模型必须是 LlamaForCausalLM（或仓库里 `csrc/models/` 下注册过的其他架构）。
* 如果模型目录里 chat 模板放在 `chat_template.jinja` 而 `tokenizer_config.json` 没有 `chat_template` 字段，server 启动 OK，但 chat 接口会报 `tokenizer.chat_template is not set`。注入：

  ```bash
  cd /home/kylin/zhangyue/model/<NEW_MODEL_DIR>
  cp tokenizer_config.json tokenizer_config.json.bak
  python3 - <<'EOF'
  import json
  cfg = json.load(open("tokenizer_config.json"))
  cfg["chat_template"] = open("chat_template.jinja").read()
  json.dump(cfg, open("tokenizer_config.json","w"), ensure_ascii=False, indent=2)
  EOF
  ```

* 把 §4 命令里的 `--model=` 路径改成新模型即可。
