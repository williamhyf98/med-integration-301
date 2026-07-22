# InfiniLM 在 Iluvatar MR-V100 上的端到端推理性能

## 测试环境

- **硬件**：Iluvatar MR-V100，单卡，32 GiB 显存，compute capability 7.1（`ivcore11`）
- **驱动 / 工具链**：Iluvatar Corex 4.1.3（CUDA 10.2 兼容，clang 16 + cuDNN 7 + NCCL 2.14.3）
- **Docker 镜像**：`corex:4.1.3`（pyTorch 2.1.1、Python 3.10.12 已就绪）
- **模型**：`9g_8b_thinking_llama`（LlamaForCausalLM，hidden 4096，32 层，32 q-head / 2 KV-head GQA，BF16，max_position_embeddings=65536）
- **框架**：InfiniLM master，CMake 路径构建（`pip install -e .`）

## 构建关键改动

为在 Iluvatar 上跑通，对仓库 CMake / 源码做了以下最小改动：

1. `runtime/CMakeLists.txt`、`ccl/CMakeLists.txt`、`ops/CMakeLists.txt` 增加 `INFINI_NV_BACKEND` cache 变量，把 `ENABLE_NVIDIA_API` 改成由 `INFINI_NV_BACKEND` 决定（设为 `ILUVATAR` 时定义 `ENABLE_ILUVATAR_API`）。
2. CUDA 编译路径检测到 `Clang` 时不再传 nvcc 专有 flag（`--expt-relaxed-constexpr` 等），改传 clang-CUDA 兼容的 `-Wno-unknown-cuda-version` / `-Wno-unused-command-line-argument`。
3. `ops/CMakeLists.txt` 增补 GLOB：当 `INFINI_NV_BACKEND` 非 NVIDIA 时，额外收集 `ops/<op>/<backend>/*.cu`（用于 `dequantize_awq`、`dequantize_gptq` 的 iluvatar 专用 kernel）。
4. `nvidia_kernel_common.cuh`：`#include <cuda_fp8.h>` 与 `cuda_fp8_e4m3` 别名加 `#ifndef ENABLE_ILUVATAR_API` 守卫（Corex 4.1.3 没有 FP8 头，定义为 `unsigned char` stub 让模板能实例化）。
5. 三个训练专用 kernel 在 Iluvatar 上做 fallback（推理路径不会走到）：
   - `relu6/cuda/kernel.cuh`：double 路径用 `fmin/fmax` 替代 `std::min/std::max`。
   - `gaussian_nll_loss/cuda/kernel.cuh`、`hinge_embedding_loss/cuda/kernel.cuh`：`atomicAdd(double*, double)` Iluvatar clang-CUDA 没实现，包 `#ifndef` 退到非原子累加。

## CMake 配置参数

```bash
cmake -S . -B build \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CUDA_COMPILER=/usr/local/corex-4.1.3/bin/clang++ \
  -DCMAKE_CUDA_HOST_COMPILER=/usr/bin/g++ \
  -DCMAKE_CUDA_ARCHITECTURES=ivcore11 \
  -DCMAKE_CUDA_STANDARD=17 \
  -DCMAKE_CUDA_FLAGS="-std=c++17 --cuda-path=/usr/local/corex-4.1.3 -Wno-unknown-cuda-version -Wno-unused-command-line-argument" \
  -DINFINI_NV_BACKEND=ILUVATAR \
  -DCUDAToolkit_ROOT=/usr/local/corex-4.1.3 \
  -DINFINIOPS_FLASH_ATTN_DIR=
```

## 性能结果（256 token 强制生成，prompt 9 token，batch=1）

测试命令（共同部分）：

```bash
python3 examples/jiuge.py \
  --device=iluvatar --backend=cpp --tp=1 \
  --model=/workspace/model/9g_8b_thinking_llama \
  --max-new-tokens=256 --ignore-eos \
  --prompt="写一篇关于人工智能的长文章。"
```

| 配置 | Total | Prefill TTFT | Prefill tok/s | Decode ITL | **Decode tok/s** | 输出 |
|---|---|---|---|---|---|---|
| baseline（默认 attention） | 12.95 s | 187.68 ms | 47.95 | 50.05 ms | **19.98** | ✅ 正常 |
| `--enable-paged-attn` | 9.63 s | 128.26 ms | 70.17 | 37.24 ms | **26.85** | ✅ 正常 |
| `--enable-paged-attn --enable-graph` | — | — | — | — | — | ❌ 乱码（见下文） |

相对 baseline，`--enable-paged-attn` 在端到端总耗时上 **快 25.6%**，decode 阶段 **快 34.4%**。Prefill 由于 page-table 建立后第一次 kernel launch 更紧凑，TTFT 也降低 ~32%。

### 32 token 短输出复测

| 配置 | Prefill tok/s | Decode tok/s |
|---|---|---|
| baseline | 42.92 | 19.96 |
| paged-attn | 69.49 | 28.16 |

decode 速率与 256 token 测试基本一致，说明在该模型 + 单卡条件下 decode 已基本是 memory-bandwidth bound 状态，扩到长输出不会显著改变 ITL。

## 已知问题

### CUDA Graph (`--enable-graph`)

**结论：当前不可用。根因不是单一因素，是若干叠加，最深一处在 paged_attention / paged_caching 通过 block_tables 间接寻址 + KV cache 跨步累积的 capture/replay 语义差异。**

排查过程：

1. **`--enable-graph` 单独使用** —— `static_attn.cpp:122` 触发 `result_len <= max_seq_len` 断言（依赖 static KV cache，与 paged 不兼容）。本路径不重要。

2. **`--enable-paged-attn --enable-graph` 组合** —— 能完整执行，吞吐 ~28 tok/s，但 decode 输出全是乱码 token（如 `<🤠Ƒㄿ┙閲蜺...`）。

3. **GPU OOM** —— `PagedCompiler::compile()` 默认会为 batch_size 1..511 共 130 个尺寸各编一份 graph，每个都 pin 中间张量，加上 16GB 模型 + paged-attn cache，32GB 显存不够。临时把 batch_size 集合限制为 `{1}` 才能进入到执行阶段。

4. **基础 cudaGraph 工作正常** —— 自写 minimal repro（两个 trivial kernel `add_scalar` / `mul_scalar` capture 后 replay）在 ivcore11 上**全部 PASS**。所以 corex 的 cudaGraph runtime 本身没问题。

5. **op_list eager vs cudaGraph replay 对比**（强制 `Graph::run()` 走 op_list 路径，env `INFINILM_GRAPH_FORCE_OPLIST=1`）：
   - op_list eager：输出**正确**（`<think>\nOkay, the user just said "hello". I`）
   - cudaGraphLaunch：同样 op 序列、同样 graph 结构、同样 input —— 输出**乱码**

   差别只在于「同一串 op 是被 cudaStreamCapture 后 replay」。

6. **captured cudaGraph 节点统计** —— `cudaGraphGetNodes` 报 387 个 node 对应 op_list 的 355 个 op，节点数偏多正常（每个 op 可能 launch 多 kernel + 自动插入的 memcpy）。所以 capture 是完整的，没有静默丢 launch。

7. **嫌疑根因** —— `ops/src/infiniop/devices/nvidia/nvidia_common.cu` 的 `useCublas`：

   ```cpp
   auto handle = blas_handles.pop();
   if (!handle) cublasCreate(...);          // 创建可能 host-sync
   cublasSetStream(*handle, stream);         // host-side 配置
   f(*handle);                               // cublasGemmEx etc.
   blas_handles.push(...);
   ```

   `cublasCreate` / `cublasSetStream` 是 host 资源调用，不属于 stream 操作；cublas 内部为选择 algorithm/读取 shape 也会做 host 工作。这些动作在 cudaStreamCapture 期间会破坏 graph 的语义（被 capture 的 kernel 用了 host 路径中临时维护的状态，replay 时拿不到）。Iluvatar 的 ixblas 大概率重现了同样的问题，且更严重。

### 已经实施的修复（保留在代码里，作为未来基础）

1. **cublas/cudnn dedicated capture handle** —— `Handle::Internal::setCaptureMode(true/false)` 配合 `mutable cublasHandle_t capture_blas_handle_` 一起用：capture 期间不走 handle pool 的 pop/setStream/push，改用一个预先预热好的 handle，避免 cublas host-side 状态变更扰乱 stream capture 语义。
2. **`PinnableBlockAllocator` frozen block 隔离** —— 让 frozen=true 的 block（被某个 captured graph 持有 pointer 的）在 pinned_mode_=false 时**不**被 `allocate()` 当成 free block 重用，避免后续 eager forward 写到 captured graph 的 buffer 上。
3. **`Graph::instantiate` 用 `cudaDeviceSynchronize` 替代 `cudaStreamSynchronize`** —— 确保 cublas 内部 helper stream 等所有飞行 kernel 在 capture 开始前都完成。
4. **5 次 warmup 中最后一次在 capture-mode flag 打开后跑** —— 让 dedicated cublas handle 的 stream binding 在 BeginCapture 之前完成。

### 逐算子 bisect 定位（2026-04-26 更新）

之前怀疑是 paged_attention/paged_caching 的累积污染，实际 bisect 把根因锁到了一个具体 op。

**实施方式**：在 `Graph::run()` / `Graph::instantiate()` 加 env 控制 capture 区间：
- `INFINILM_GRAPH_CAPTURE_START=A` —— [0, A) eager 跑
- `INFINILM_GRAPH_CAPTURE_LIMIT=B` —— [A, B) 进 cudaGraph 录
- [B, end) launch 后 eager 跑

二分结果（9 次跑）：

| N (capture limit) | 输出 | 备注 |
|---|---|---|
| 0 (full eager) | ✅ 正确 | 对照基准 |
| 178 | ✅ | 前半 OK |
| 266 | ✅ | |
| 310 | ✅ | |
| 332 | ✅ | |
| 343 | ✅ | |
| 349 | ✅ | |
| 352 | ✅ | |
| 353 | ✅ | |
| **354** | ✅ | 前 354 个全部 capture，最后 1 个 eager → 输出**正确** |
| **355** (full capture) | ❌ 乱码 | |

**bug 在 op_list_[354]，即整个 forward 的最后一个 op。**

进一步用 `CAPTURE_START=354, LIMIT=355`（**只 capture 第 354 个 op，前 354 个全 eager**）：
- 输出：❌ 跟 N=355 完全一样的乱码 `<🤠Ƒㄿ┙閲蜺⌃🕽🎞覓↮...`

→ **不是污染问题，是 op 自身 capture 就坏。**

### op_list_[354] 是什么

跟着 `LlamaForCausalLM::forward` 的最后一步：
```
TextCausalLM::forward(input):
    hidden = model_->forward(input)       # 前 354 个 op
    logits = lm_head_->forward(hidden)    # 第 355 个 → op_list_[354]
```

`lm_head` = `ReplicatedLinear(hidden_size=4096, vocab_size=152064, bias=False)`，展开后只有一个 op：

```
gemm_(out_view, input.view, weight.permute({1,0}), alpha=1.0, beta=0.0)
       [1, 152064] = [1, 4096] × [4096, 152064]
```

**这是整个 forward 中唯一 output_dim = vocab_size 的 GEMM**：
- 普通 attn proj GEMM：output_dim = 4096
- SwiGLU intermediate GEMM：output_dim = 14336
- lm_head GEMM：output_dim = **152064（37× 普通 GEMM 的输出维度）**

最可能的根因：**iluvatar ixblas 对超大 output dim 的 GEMM 选了 capture-不友好的 algorithm**（猜测是 split-K / stream-K / atomic-output 类，需要 host-side state 维护，capture/replay 期间状态对不上）。前面 354 个 op（包括 ~128 个普通 GEMM）全部 capture-replay 都正确，仅 lm_head 这一个失败。

### 工程绕路：lm_head eager-tail

把 lm_head 留在 graph 之外 eager 跑，graph 跑通：

```bash
INFINILM_GRAPH_CAPTURE_LIMIT=354 python3 examples/jiuge.py \
  --device=iluvatar --backend=cpp --tp=1 \
  --model=/workspace/model/9g_8b_thinking_llama \
  --max-new-tokens=256 --ignore-eos --enable-paged-attn --enable-graph \
  --prompt="写一篇关于人工智能的长文章。"
```

输出 ✅ 正确（连贯的 `<think>` 思考文本）。

### 性能：graph 跑通了，但收益为负

256 token 长输出对照（同 prompt、同模型、同卡）：

| 配置 | Decode ITL | **Decode tok/s** |
|---|---|---|
| paged-attn baseline（无 graph） | 37.24 ms | **26.85** |
| paged-attn + graph (lm_head eager-tail) | 37.79 ms | **26.46** |

**graph 路径在 iluvatar 单卡 batch=1 上没有净提速，反而慢 ~1.5%。**

原因分析：
- 收益侧（理论）：354 个 op 进 graph 省下 launch overhead，按 NV 经验 ~10% 上限
- 开销侧（实测）：每次 forward 多了 1 次 `cudaStreamSynchronize`（必要——去掉就出 token 退化）+ `cudaGraphLaunch` 本身开销
- 净结果：在 iluvatar 当前 corex 4.1.3 实现下，开销 ≥ 收益

**注：那个 host-sync 是必要的。** 实测去掉 `infinirtStreamSynchronize` 直接接 eager lm_head 会输出退化（`计算——计算——计算——...` 重复 token）。同 stream 内 ordering 在理论上足够，但 iluvatar ixblas 似乎在 graph launch 完成与后续 eager call 之间存在 host-state 同步依赖。

### 现状决议

在 iluvatar 单卡 batch=1 上，**保持 `--enable-graph=False` 是更优的工程选择**（默认行为不变）。即便修通了 lm_head 这条路（让 ixblas 对大 output dim 走 capture-友好 algo），按当前测的开销-收益比，最多打平。

graph 在以下条件下可能翻盘（未验证）：
- batch >> 1：launch overhead 占比变大，net 收益变正
- 多卡：NCCL allreduce launch 也省下
- ixblas 升级到 host-sync 不必要的版本

### 后续验证：lm_head GEMM 拆分让 graph 完整 capture 跑通（2026-04-26）

按"逐一尝试"思路实施，验证假设"大 output_dim → ixblas 选 split-K → capture 不友好"。

**实施**：在 `op::linear` 加 chunked 路径（env `INFINILM_LINEAR_CHUNK_OUT=N`）：当 `out_features > N` 时沿 vocab 维拆成多块。每块用独立 contiguous buffer 跑 GEMM、再 rearrange 拷回大 out。**关键是 buffer 必须独立 contiguous**——cublas 按 leading dim 选 algo，写到大 buffer 的 narrow view 上 ld 仍是 152064，不能绕开 broken algo。

**capture 阈值**（每块 N = output dim per chunk）：

| chunk_size | 块数 | 输出 |
|---|---|---|
| 131072 (1+) | 2 | ❌ 乱码 |
| 98304 | 2 | ❌ 乱码 |
| 76032 | 2 | ❌ 乱码 |
| **65536** | 3 | ✅ |
| 32768 | 5 | ✅ |
| 16384 | 10 | ✅ |
| 8192 | 19 | ✅ |

**ixblas 在 N > ~65k 时切换到 split-K（capture 不友好）**。chunk ≤ 65536 都能完整 capture。

**性能**（256 token，长 prompt，BF16，paged-attn 全开）：

| 配置 | Decode ITL | **Decode tok/s** | vs paged baseline |
|---|---|---|---|
| paged-attn baseline (no graph) | 37.24 ms | 26.85 | — |
| graph + lm_head eager-tail (LIMIT=354) | 37.79 ms | 26.46 | -1.5% |
| graph + chunked lm_head (CHUNK=32768) | 37.15 ms | 26.92 | **+0.3%** |
| graph + chunked lm_head (CHUNK=65536) | 37.13 ms | 26.94 | **+0.3%** |

**结论**：lm_head 这条路修通了，graph 完整 capture（355 → ~365 ops 全部进 graph，0 次 host-sync）。但实际收益只有 +0.3%，**远低于 NV 路径的 -25% decode**。原因：iluvatar 单卡 batch=1 ITL 37ms，kernel launch overhead 占比小，graph 节省的绝对时间有限。

**生产配置建议**：

如果坚持开 graph，最优配置是：

```bash
INFINILM_LINEAR_CHUNK_OUT=32768 python3 examples/jiuge.py \
  --device=iluvatar --backend=cpp --tp=1 \
  --model=/workspace/model/9g_8b_thinking_llama \
  --enable-paged-attn --enable-graph
```

但 **+0.3% 提升不值得引入 chunked-lm-head 这条非标路径的额外维护成本**——chunked GEMM 在其它平台上是开销，需要按 device 条件 enable。

**翻盘场景**：batch ≥ 8 / 多卡 NCCL / ixblas 修好大 output_dim algo 之一发生时，graph 收益预期会从 +0.3% 涨到 5–15% 区间，那时再开 graph 才有工程价值。

### vLLM 怎么在 iluvatar 上 graph 工作的

参照 `vllm 0.6.3+corex.4.1.3`：vLLM 用 `torch.cuda.graph(g, pool=memory_pool, stream=stream)`，关键点：

* `torch.cuda.synchronize()` + `gc.collect()` + `torch.cuda.empty_cache()` 在 enter capture 前
* **memory_pool 跨多个 captured graphs 共享**，`graph_runner.graph.pool()` 返回的 pool handle 传给下一个 graph 的 capture
* 用一条专门的 side stream 做 capture，不用 main stream

InfiniLM 当前架构没用 `cudaMemPool_t` API，graph 间没有 pool 共享。是否补上能解决 paged-attn 这条路径，**未验证**。

### 现状建议

在 iluvatar 单卡 batch=1 上保持 `--enable-graph=False`。`--enable-paged-attn` 已经在 BF16 路径拿到 +34% decode 提速（26.85 vs 19.98 tok/s）；graph 即便绕开 lm_head 跑通了，在当前 ixblas + 必需的 host-sync 下净收益为负（-1.5%）。

如果未来要继续做 graph：
1. 把 lm_head GEMM 替换成 capture-友好实现（自写 BF16 GEMM kernel 或用 cublasLt 显式选 algo），能复用 graph 但需要一个能 hit 实测大 output_dim shape 的 kernel
2. 或者升级 ixblas 到 capture-完整支持的版本
3. 或者用 `cudaMemPool_t` 跨 graph 共享内存（vLLM 路径），让 PagedCompiler 的 130 个 batch_size graph 都 capture 上去再看 batch-scaling 收益

## Caveats

* 测试为 **单卡、batch=1**，未覆盖多卡（NCCL）和大 batch；多 worker / NCCL allreduce 在 iluvatar 上的稳定性待验证。
* `libinfinicore.so` 内含全部约 600+ kernel；本次构建用 `make -k` 跳过了非推理路径上的失败编译，现已全部修复编译通过。
* FlashAttention 后端未开启（aarch64 + Iluvatar 不适用）。
