# vLLM 离线运行包

自包含的 vLLM OpenAI 兼容服务（**不含模型权重**），供 `med-integration-offline` 等业务在断网环境调用。

## 目录

```
vllm-offline/
  config/config.env          # 端口、权重路径、TP 等
  runtime/python/            # conda-pack 解压后的 Python+torch+vLLM
  runtime/python-runtime.tar.gz
  scripts/{start,stop,status,smoke}.sh
  logs/  run/
```

## 部署

1. 将本目录拷到目标机（x86_64 + NVIDIA 驱动，需能跑 CUDA 12.8 的 PyTorch）。
2. 若只有 `python-runtime.tar.gz`、尚未解压：

```bash
cd /path/to/vllm-offline
mkdir -p runtime/python
tar -xzf runtime/python-runtime.tar.gz -C runtime/python
./runtime/python/bin/conda-unpack
```

3. 把权重放到本地目录，编辑 `config/config.env`：

```bash
MODEL_PATH=/data/models/qwen3.6-27B-E0-16k   # 必填
SERVED_MODEL_NAME=G9-V-Med                     # 须与业务 LLM_MODEL_ID 一致
VLLM_PORT=8030
TENSOR_PARALLEL_SIZE=1                       # 多卡时改为卡数
MAX_MODEL_LEN=16384                          # 按显存调整
```

4. 启动 / 状态 / 冒烟 / 停止：

```bash
./scripts/start.sh
./scripts/status.sh
./scripts/smoke.sh
./scripts/stop.sh
```

业务侧 `LLM_API_BASE` 指向 `http://<本机IP>:8030/v1`。

## 版本基线

由现网 `Med_display` conda 环境克隆后 **conda-pack**（可迁移、目标机无需 conda）：

- Python 3.11
- torch 2.10.0+cu128
- vLLM `0.17.2rc1.dev195+gc57d38d60`（与 G9-V-Med-Demo 一致）

归档约十余 GB（含 CUDA 运行时库）；**不含模型权重**。

## 显存说明

BF16 约 27B 权重体积很大，**单卡 4090 24GB 无法直接加载完整 BF16 27B**。目标机需按卡数/量化方案自行改 `TENSOR_PARALLEL_SIZE`、`MAX_MODEL_LEN`、`DTYPE` 等；本包不写死 GPU 拓扑。

## 与业务包对接

见同级或并列的 `med-integration-offline`：`config/config.env` 中 `LLM_API_BASE` / `LLM_MODEL_ID` 与本包 `SERVED_MODEL_NAME`、端口对齐即可。
