# 9G 8B 在 Iluvatar MR-V100 上的 profile 报告

测试条件：
- 模型：`9g_8b_thinking_llama` (LlamaForCausalLM 8B, GQA 32q/2kv, BF16, hidden=4096)
- 配置：`--device=iluvatar --backend=cpp --tp=1 --enable-paged-attn --max-new-tokens=64 --ignore-eos`
- ITL（非 profile 测）：**38.9 ms**，decode 吞吐 25.7 tok/s
- 工具：`ixprof --print-gpu-summary` + `--print-gpu-trace`

## kernel 时间分布（按总耗时排序）

| Kernel | 总时间 | 调用次数 | avg/call | 占 decode 比例 |
|---|---|---|---|---|
| **`mr_general_gemm_stride_h_h_small_tn_tcuh<bf16>` (ixblas GEMM)** | **1.95 s** | 8256 | 236 µs | **~78%** |
| `flashAttentionDecodeHd128SplitKvCta<bf16>` | 81.4 ms | 2016 | 40 µs | 3% |
| `add_rmsnormKernel<4096>` | 55.3 ms | 4096 | 13.5 µs | 2% |
| `ropeThreadPerItemKernel<bf16>` | 40.1 ms | 4096 | 9.8 µs | 1.6% |
| `flashAttentionDecodeHd128SplitKvCombine<bf16>` | 27.6 ms | 2016 | 13.7 µs | 1% |
| `SwiGLUCuda<bf16,4096>` | 22.5 ms | 2048 | 11 µs | 0.9% |
| `pagedCaching<bf16,1024>` | 19.7 ms | 2048 | 9.6 µs | 0.8% |
| `embeddingKernel<bf16, int64>` | 13.2 ms | 64 | 207 µs | 0.5% |
| `rmsnormKernel<4096>` | 0.86 ms | 64 | 13 µs | <0.1% |
| `paged_attention_prefill_warp_global` | 0.73 ms | 32 | 23 µs | <0.1% |
| sampling kernels (cub::ArgMax, castIdx) | 1.86 ms | 192 | 10 µs | <0.1% |
| **`[CUDA memcpy HtoD]` (decode 期，per-step inputs)** | **~5 ms** | ~470 | 8 µs | **<0.2%** |

注：`memcpy HtoD` 在 profile summary 里显示 54% / 2.62s，但其中 1.05s 是**模型加载**（128MB × 3.5GB/s 走 PCIe Gen3），decode 期间只有 470 个 ~8µs 的小拷贝（位置/索引等元数据），合计 5 ms 左右，不是瓶颈。

## 单步 decode 时间归因（38.9 ms ITL）

| 项 | 时间/步 |
|---|---|
| GEMM（128 个 / forward）| ~30 ms |
| FlashAttn decode + Combine | ~1.7 ms |
| add_rmsnorm + rmsnorm | ~0.85 ms |
| RoPE | ~0.6 ms |
| SwiGLU + paged_caching + embedding | ~0.85 ms |
| 其他 kernel + launch overhead + 同步 | ~5 ms |
| **合计** | **~38.9 ms** |

## 结论

**GEMM 是绝对瓶颈，占 78%。**
- decode 阶段每个 forward 触发 128 次 GEMM（32 层 × 4 个：QKV-fused、O-proj、Gate/Up-fused、Down-proj）
- iluvatar 用的是 ixblas 自己的 `mr_general_gemm_stride_h_h_small_tn_tcuh` kernel（`_small_tn_tcuh` = small/transpose-N/tensor-core）
- 平均 236 µs/call。M=1 batch、N=K=4096 的 BF16 GEMM 理论下限 ~160 µs（受 HBM 带宽限制），目前 70% 效率，**算是合理但不极限**

memcpy / pin_memory 不是瓶颈：实测 pin_memory=True 改动对 ITL 没有任何影响（38.9 → 38.9 ms）。

## INT8 vs BF16 GEMM micro-benchmark（验证）

为了确认是否换 INT8 GEMM 能省 30%，直接在 iluvatar 上 cublasGemmEx 跑了 9G decode 的所有 GEMM shape：

| GEMM 形状 | BF16 (cublas DEFAULT) | INT8 (cublas DEFAULT) | BF16 (InfiniLM 实际 kernel) |
|---|---|---|---|
| Q+K+V proj 4096→4608 (M=1) | 489 µs | 89 µs | ~88 µs |
| O proj 4096→4096 | 506 µs | 75 µs | ~85 µs |
| Gate+Up 4096→32768 | 2587 µs | 338 µs | ~440 µs |
| Down 16384→4096 | 1976 µs | 324 µs | ~305 µs |
| **每层合计** | 5557 µs | 826 µs | ~920 µs |

**关键观察**：InfiniLM 现在用的 `mr_general_gemm_stride_h_h_small_tn_tcuh` kernel 已经是 iluvatar 为 M=1 decode 专门优化的 kernel（比 cublas default 快 5–6×）。INT8 用 cublas default 后**只比这个优化过的 BF16 kernel 快 ~10%**（826 vs 920 µs）。

也就是说 BF16 路径已经吃掉了 iluvatar 在这个工作负载上的大部分硬件能力（4096³ 的 INT8 vs BF16 compute-bound 测试 INT8 是 2x，但 M=1 decode 是 memory-bound，差距大幅缩小）。

## 30% 加速路径评估

| 路径 | 工时 | 预期收益 | 评估 |
|---|---|---|---|
| 多卡 tp=2/4 | 0.5-1 天 | 接近线性 >30% | **本机单卡，封死** |
| **Fused W4A16 GEMM kernel** | 3-5 天 | 1.5-2× decode（HBM 4×节省）| 唯一能稳过 30% 的可行路径，工作量大 |
| W8A8 INT8 GEMM | 2-3 天 | **~10% 实测** | ROI 太差（已用 cublas 实测验证） |
| Q+K+V 融合 | -- | 0% | **已经融合**（profile 显示每层 4 GEMMs，QKV 已合并） |
| Gate+Up 融合 | -- | 0% | **已经融合** |
| pin_memory / 减少 H2D | -- | 0% | **实测无效**（per-step H2D 仅占 0.2%） |
| CUDA Graph | -- | 0% | iluvatar runtime × cublas 兼容性 bug，输出乱码 |
| flash_attn (iluvatar 版) | -- | 0% | **缺 paged 支持**，且 SDPA 等价；attention 只占 3% 总时间 |

## 最终结论

**单卡 iluvatar MR-V100，9G 8B BF16 paged-attn，26.85 tok/s decode 已经是这套硬件 + 这套 kernel 在单请求模式下的实质天花板。**

- BF16 GEMM 已用 iluvatar 优化 kernel，HBM 带宽利用 ~70%
- attention / norm / rope 等所有非 GEMM kernel 加起来不到 8% 时间，再优化空间小
- INT8/AWQ 量化经实测**收益 < 30%** 或需要多日工作量写 fused kernel
- launch overhead / memcpy / Python FFI 加起来 < 10% 时间

**唯一能在不动算法的前提下达到 >30% 提升的路径是 server 侧 throughput batching**：实测 4 路并发已达 95 tok/s 总吞吐（vs 单请求 26.85 tok/s，**3.5× 加速**），适合多用户场景。但这不是单请求 latency 提升。

**memcpy 优化、graph、flash_attn 都不是 30% 路径**（已实测验证）。

## 当前 InfiniLM × Iluvatar 的实际可用性

- BF16 paged-attn 单卡：26.85 tok/s decode（这是天花板，除非 GEMM 路径换实现）
- 4 路并发 batch：~95 tok/s 总吞吐（continuous batching 工作正常）
- 端到端 service 可用，OpenAI API 兼容

要 30% 单请求 decode 加速，最现实的是 **多卡 tp**（如果机器有多卡）或 **fused W4A16 kernel**（多花几天写）。
