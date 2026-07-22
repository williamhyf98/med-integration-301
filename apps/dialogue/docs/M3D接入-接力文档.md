# M3D 3D 影像对话接入 —— 接力文档

> 本文档面向「接手继续做」的 agent / 开发者。读完即可在不丢上下文的情况下接着推进。
> 配套记录：`docs/changelog.md`（变更日志）、`docs/todo.md`（待办与每日记录）、`docs/实验记录.md`。
> 最后更新：2026-06-09

---

## 0. 一句话现状 + 立刻能做的下一步

**现状**：第一层「3D volume 真实上传 + 预处理 + 展示」已前后端打通；M3D-LaMed-Phi-3-4B 权重已下载并完整性校验通过；**M3D adapter MVP 已跑通**（venv 依赖、加载自测、独立服务 8200、`/chat volume_vids` 路由、前端 `handleSend` 注入）。

**立刻下一步（按顺序）**：
1. 浏览器端验收 5177：上传/选择 3D volume → 提问 → 聊天区显示 M3D 回答 → 历史记录可回放。
2. 固化 M3D 服务部署：把 `m3d_service.py` 写入 tmux/启动脚本/健康检查，避免手动启动。
3. 优化输出：M3D 原模型偏英文，需做中文 prompt 包装或后接现有中文模型翻译/总结；多 volume 需要模板或限制策略。

> ⚠️ **关键决策已定**：不要试图在 `Med_display` 里加载 M3D。原因见 [§4 环境结论](#4-环境结论关键已决策)。

---

## 1. 整体路线（三层架构）

```
┌─ 第一层：volume 上传与展示（模型无关）  ✅ 已完成
│   用户上传 .nii/.nii.gz/.npy → volume3d.py 解析/归一化/切片化
│   → 前端幻灯片（Slideshow3D / Picker3D / SliceViewer）展示
│
├─ 第二层：M3D adapter（CT/MRI 通用 3D-MLLM）  ✅ MVP 已跑通
│   build_m3d_input(vid) → (1,32,256,256) → m3d_service.py → /chat SSE/DB
│
└─ 第三层：Photon adapter（原生 3D volume MLLM，第二条路线）  ⬜ 后置
    .nii.gz → RAI/1mm/364³/HU clip 预处理 → Photon → 报告
```

用户原话目标：用户在 5177 聊天框上传/选中一批 3D volume，在对话里对这些 3D 影像提问，模型回答（VQA / 报告生成）。

---

## 2. 已完成（现在就能用的东西）

### 2.1 后端：`volume3d.py`（模型无关体数据层）
路径：`/local_data/huojianfan/med-integration-301/volume3d.py`

| 函数 | 作用 |
|---|---|
| `ingest_volume(file_bytes, filename)` | 落盘 + 解析 + 归一化 + 写预览切片 PNG + meta.json，返回 meta（含 `vid`/`n_slices`/`orig_shape`/`spacing`/`thumb_index`） |
| `get_meta(vid)` | 读 meta.json |
| `slice_path(vid, index)` | 第 index 张预览切片 PNG 路径（越界返回 None） |
| `build_m3d_input(vid)` | **关键**：生成并缓存 M3D 输入 `(1,32,256,256)` float32 0-1，存 `m3d_input.npy`，返回路径 |
| `list_volumes()` | 列出所有已上传 volume 的 meta |

存储结构：`volume3d_store/<vid>/{raw.<ext>, meta.json, slices/000.png..., m3d_input.npy}`
（根目录可用环境变量 `VOLUME3D_ROOT` 覆盖）

依赖：numpy / nibabel / scipy / PIL（Med_display 已具备；纯 CPU，无 GPU 依赖）。

### 2.2 后端：`serve_vllm.py` 的 `/volume/*` 接口
路径：`/local_data/huojianfan/med-integration-301/serve_vllm.py`（`import volume3d` 在 line 46；接口在 line 2181+）

| 接口 | 说明 |
|---|---|
| `POST /volume/upload` | form 字段 `file`，调用 `ingest_volume`，返回 meta |
| `GET /volume/list` | 返回 `{"volumes": [...]}` |
| `GET /volume/{vid}` | 返回单个 meta |
| `GET /volume/{vid}/slice/{index}` | FileResponse 返回 PNG 预览切片 |

### 2.3 前端：`MedSlideshow.jsx` / `Gallery3D.jsx` / `App.jsx`
- `Picker3D`：选择器，支持「⬆ 上传本地 3D」（`.nii/.nii.gz/.npy` 多选）+ 框选/框选取消 + 内置数据集挑选。
- `Slideshow3D`：聊天顶部幻灯片。单 volume 直接切片层展开；多 volume 立方体堆叠卡 coverflow，可钻取/返回。
- `SliceViewer`（在 `Gallery3D.jsx`，被复用）：全屏逐层精看，支持 `startIndex` 定位。
- `App.jsx` 关键状态/接线：
  - `batch3d` 状态（line 671）：本轮对话选中的 3D 影像批次。
  - `Slideshow3D` 渲染（line 1831，`ENABLE_RAG_DEMO && batch3d.length>0`）。
  - `Picker3D onConfirm`（line 2242）：`setBatch3d(items)`。
  - `handleSend`（line 1082）：已提取上传 volume 的 `vid` 并通过 `volume_vids` 注入 `/chat`；支持只选 3D volume 即发送。

`batch3d` 单项结构（两种来源）：
- 上传：`{ vid, filename, n_slices, thumb_index, ... }`（有 `vid`）
- 数据集：`{ dataset, case_id, ... }`（无 `vid`，走 `/gallery/*`）

### 2.4 权重：M3D-LaMed-Phi-3-4B（已下载校验）
路径：`/local_data/medical/models/M3D-LaMed-Phi-3-4B/`
- 4 个分片 = 4.96+4.98+4.99+1.26 = **16.19GB**，与 `model.safetensors.index.json` 声明的 16.2GB 一致，header 逐个校验通过。
- 配套齐全：`mm_projector.bin`、`tokenizer.model`、`config.json`、`configuration_m3d_lamed.py`、`modeling_m3d_lamed.py`、`generation_config.json`、`added_tokens.json` 等。
- 已**排除** 16GB 重复的 fp32 `model.bin`（safetensors 套已够）。
- 下载脚本：`/local_data/medical/models/dl_m3d.sh`（curl 串行断点续传，走 Clash 代理 `127.0.0.1:7890` 直连 huggingface.co）。

### 2.5 M3D adapter MVP（2026-06-09 已跑通）

- venv：`/local_data/medical/envs/m3d`，关键版本：`torch 2.3.1+cu121`、`transformers 4.42.4`、`monai 1.3.0`、`numpy 1.26.4`、`protobuf 7.35.0`。
- 自测：`m3d_selftest.py` 随机体数据与真实 volume `5bc866c50d3d4e38` 均输出 `SELFTEST_OK`。
- 服务：`m3d_service.py`，启动命令：
  ```bash
  cd /local_data/huojianfan/med-integration-301
  CUDA_VISIBLE_DEVICES=0 /local_data/medical/envs/m3d/bin/python m3d_service.py
  ```
- 服务接口：`GET /health`，`POST /m3d/infer {"vid":"...","question":"...","max_new_tokens":512}`。
- 主后端：`serve_vllm.py /chat` 新增表单字段 `volume_vids`；有 vid 时绕过 vLLM，转发 M3D 服务，并以 SSE 返回。
- 前端：`App.jsx handleSend` 注入 `volume_vids`；只选 3D volume 不输入文字也能发送。

---

## 3. M3D 模型技术规格（接入前必读）

来源：`config.json` + `added_tokens.json` + `modeling_m3d_lamed.py`。

| 项 | 值 | 出处 |
|---|---|---|
| 架构 | `LamedPhi3ForCausalLM`（Phi-3-mini-4k + 3D ViT + spp projector） | config |
| 图像输入 shape | `(1, 32, 256, 256)`，float32，0-1 归一化 | `image_size=[32,256,256]`, `image_channel=1` |
| patch_size | `[4,16,16]` → 2048 patch，spp pooling /8 | config |
| **proj_out_num** | **256**（= 图像占位 token 数） | `Projector.proj_out_num` |
| **`<im_patch>` token id** | **32011** | added_tokens.json |
| seg_token `[SEG]` | 32014 | config / added_tokens |
| eos / pad | 32000 | config |
| vocab_size | 32015 | config |
| 训练基线 transformers | **4.42.0.dev0** | config |
| modeling 硬依赖 | **monai**（顶部 `from monai.networks... import`，加载即需要） | modeling line 14/21-23 |
| dtype | config 标 float32（官方 demo 也可 bf16） | config |

**调用约定（关键，照抄）**：
```python
proj_out_num = 256
image_tokens = "<im_patch>" * proj_out_num
input_txt = image_tokens + question          # 图像占位 token 放最前面
input_id  = tokenizer(input_txt, return_tensors="pt")["input_ids"]
image_pt  = torch.from_numpy(npy_1x32x256x256).unsqueeze(0)   # -> (1,1,32,256,256)
# 注意 generate 的位置参数顺序：images 在前、inputs(=input_ids) 在后
output = model.generate(image_pt, input_id, max_new_tokens=256, do_sample=False)
text = tokenizer.batch_decode(output, skip_special_tokens=True)[0]
```
> `generate(self, images=None, inputs=None, seg_enable=False, **kwargs)`（modeling line 2020）。
> `prepare_inputs_for_multimodal` 会把图像特征替换到 `inputs_embeds[:,1:1+256,:]`，所以 `<im_patch>` 必须恰好 256 个且在最前。

任务类型（M3D-LaMed 支持）：图文检索、报告生成、VQA、定位（bbox `<bx_start>`/`<bx_end>`）、分割（`[SEG]` + segvol，需 monai/额外）。**先只做 caption / VQA**（`seg_enable=False`），定位/分割后置。

---

## 4. 环境结论（关键，已决策）

**为什么不能用 `Med_display` 直接加载 M3D：**
- `Med_display` 是 **transformers 5.3.0** + torch 2.10（cu128），而 M3D modeling 基线是 transformers **4.42**，跨大版本，`Phi3Model.forward` / `generate(inputs_embeds=...)` 等行为在 5.x 已变，极可能报错。
- M3D modeling **顶部硬 import `monai`**，Med_display 没装 monai。
- 用户明确要求：**绝不改动 Med_display 现有依赖**（它在跑表格 OCR / RAG / 多模态在线服务）。

**结论**：在隔离 venv `/local_data/medical/envs/m3d`（py3.10）里装 M3D 专用依赖。已建好空壳，torch/transformers 待装。

**GPU**：当前 GPU **0-3 完全空闲**（0 MiB），4-7 各占 ~69GB（外部训练，勿动）。自测/服务用 `CUDA_VISIBLE_DEVICES=0`（float32 加载约需 ~16-20GB 显存，A800 80G 充裕）。

---

## 5. 下一步 Step-by-step

### Step A：环境准备（venv 装专用依赖）

venv 已存在：`/local_data/medical/envs/m3d`（Python 3.10.19，空壳）。

建议安装（与 M3D 训练基线对齐；网络走 Clash 代理 `127.0.0.1:7890`，pip 用清华/阿里镜像更稳）：
```bash
PY=/local_data/medical/envs/m3d/bin/python
$PY -m pip install -U pip -i https://pypi.tuna.tsinghua.edu.cn/simple
# torch：选 cu121 系（A800 + 驱动支持），约 4.x 基线时代的 2.1~2.3 即可
$PY -m pip install torch==2.3.1 --index-url https://download.pytorch.org/whl/cu121
# transformers 对齐 M3D 基线（4.42 附近；4.40~4.44 均可试，先 4.42.4）
$PY -m pip install "transformers==4.42.4" tokenizers sentencepiece accelerate
$PY -m pip install monai einops numpy nibabel scipy pillow
# 可选（定位/分割/Photon 才需要）：simpleitk pydicom
```
> 若 `transformers==4.42.4` 与 modeling 仍冲突，按报错微调版本（M3D 官方 README/requirements 通常给 4.40.x）。**不要升到 5.x。**

### Step B：加载 + 推理自测

脚本已就绪：`m3d_selftest.py`（与本文件同级，在 `med-integration-301/`）。

```bash
cd /local_data/huojianfan/med-integration-301
PY=/local_data/medical/envs/m3d/bin/python

# 1) 随机兜底：只验证「权重能加载 + 图文前向 + 能 decode」
CUDA_VISIBLE_DEVICES=0 $PY m3d_selftest.py

# 2) 真实 volume：先在 5177 上传一个 .nii.gz 拿到 vid（或看 volume3d_store/ 目录名），再：
CUDA_VISIBLE_DEVICES=0 $PY m3d_selftest.py <vid> "Please describe the findings."
```
看到末尾打印 `SELFTEST_OK` + 一段英文描述即通过。

**可能的坑 & 处理**：
- `ImportError: monai` → Step A 漏装 monai。
- `Phi3Model` 相关 TypeError / 签名不匹配 → transformers 版本太高，降到 4.42/4.40。
- 显存 OOM → 确认 `CUDA_VISIBLE_DEVICES=0`（别选到 4-7）；或加载用 `torch_dtype=torch.bfloat16`。
- `<im_patch>` 数量错 → 必须 256，且 `tokenizer(..., use_fast=False)`。

### Step C：推理服务封装

自测通过后，把 M3D 封装成**独立常驻进程**（强烈建议与 8000 主后端解耦，因为依赖环境不同：M3D 在 venv m3d，主后端在 Med_display）。

推荐做法：
- 新建 `m3d_service.py`（用 venv m3d 跑），起一个轻量 FastAPI（如端口 8200），加载一次模型常驻，提供：
  - `POST /m3d/infer`：入参 `{vid, question}` → 内部 `volume3d.build_m3d_input(vid)` → `generate` → 返回文本。
- 主后端 `serve_vllm.py`（Med_display / 8000）的 `/chat` 在检测到本轮带 3D volume 时，转发到 `http://127.0.0.1:8200/m3d/infer`，把结果作为回答（或注入上下文）。
- 启动：`CUDA_VISIBLE_DEVICES=0 /local_data/medical/envs/m3d/bin/python m3d_service.py`（建议 tmux 常驻）。

> 也可不拆进程，但那样要让 8000 后端整体迁到 venv m3d，会牵动 OCR/RAG，风险大。**优先独立进程方案。**

### Step D：前端把 batch3d 注入对话

改 `App.jsx` 的 `handleSend`（line 1082）：在构造 `formData` 时带上本轮 3D 影像的 vid 列表，例如：
```js
const volIds = batch3d.filter(v => v.vid).map(v => v.vid);
if (volIds.length) formData.append('volume_vids', JSON.stringify(volIds));
```
后端 `/chat` 解析 `volume_vids`，存在时走 Step C 的 M3D 路由（多 volume 先支持「逐个推理后拼接」或先限制单 volume）。
> 数据集来源（无 vid，只有 dataset/case_id）的 volume 若也要喂模型，需要先在 `volume3d` 里加「从 gallery case 物化成 volume」的函数，或当前阶段只支持「上传的 volume」走模型，数据集仅供浏览。建议先只接「上传 volume」。

---

## 6. Photon 路线（第三层，M3D 之后）

- 仓库：`alibaba-damo-academy/Photon`（原生 3D volume MLLM）。
- 输入：`.nii.gz`；预处理：RAI 重定向、spacing `(1,1,1)`、center crop/pad 到 `(364,364,364)`、HU 裁剪 `[-1000,1000]`。
- 依赖更重：`SimpleITK` / `monai` / 可能 `ms-swift` + 专用权重（尚未下载）。
- 接入方式同 M3D：在 `volume3d.py` 加 `build_photon_input(vid)`，另起独立服务进程，主后端按模型选择路由。
- 权重未下载；下载沿用 `dl_m3d.sh` 的 curl + Clash 代理思路。

---

## 7. 文件 / 接口 / 端口 速查

**关键文件**：
- 体数据层：`med-integration-301/volume3d.py`
- 主后端：`med-integration-301/serve_vllm.py`（`/volume/*` 在 line 2181+，`/chat` 在更上方）
- 前端：`med-integration-301/g9v_med/src/{App.jsx, MedSlideshow.jsx, Gallery3D.jsx}`
- M3D 自测：`med-integration-301/m3d_selftest.py`
- M3D 权重：`/local_data/medical/models/M3D-LaMed-Phi-3-4B/`
- M3D 下载脚本：`/local_data/medical/models/dl_m3d.sh`
- 存储：`med-integration-301/volume3d_store/<vid>/`（运行时生成，建议 .gitignore）

**环境**：
- `Med_display`（conda）：主后端 / OCR / RAG，transformers 5.3，**不动**。
- `/local_data/medical/envs/m3d`（venv，py3.10）：M3D 专用，待装依赖。

**端口/服务（演示态）**：
- 8000：`serve_vllm.py` 主后端（当前以 `DEMO_SKIP_MODEL_STARTUP=1` 跑，零显卡）。
- 5177：前端 `npm run dev:rag`（`VITE_ENABLE_RAG_DEMO=true`），演示 `http://10.31.112.13:5177/`。
- 8100：vLLM 多模态（`VLLM_49000_PORT=8100`，按需）。
- 8200（规划）：M3D 推理独立服务。
- 代理：Clash `127.0.0.1:7890`，控制台 `127.0.0.1:9090`。

---

## 8. 坑清单（踩过的 / 要注意的）

1. **transformers 版本**：M3D 基线 4.42，Med_display 是 5.3，不兼容 → 必须独立 venv，且 transformers 别超 4.4x。
2. **monai 是加载期硬依赖**：modeling 顶部就 import，不装直接加载失败。
3. **`<im_patch>` 必须 256 个且在 prompt 最前**，`tokenizer(use_fast=False)`，否则图像特征替换错位。
4. **GPU 选卡**：只用 0-3（空闲），别碰 4-7（外部训练）。
5. **代理副作用**：`HF_ENDPOINT=hf-mirror` 与 `http_proxy` 同时设会让 mirror 也走代理变慢；curl 直连 huggingface 反而稳。下载已完成，这条留作记录。
6. **数据集来源 volume 无 vid**：当前只有「上传的 volume」有 `build_m3d_input` 可用；数据集 case 要喂模型需额外物化。接入阶段建议先只支持上传 volume。
7. **多 volume 喂模型**：M3D 单次吃一个 volume；多 volume 先逐个推理再拼接，或前端限制单 volume 提问。
8. `volume3d_store/` 是运行时产物，体积可能大，提交前确认是否需要忽略。

---

## 9. 给接手者的最短路径 TL;DR

```
A. 装依赖：venv m3d 装 torch(cu121,2.3.x) + transformers==4.42.4 + monai + 常用包
B. 自测：CUDA_VISIBLE_DEVICES=0 .../m3d/bin/python m3d_selftest.py  → 看到 SELFTEST_OK
C. 封装：写 m3d_service.py（venv m3d，端口 8200，模型常驻），/m3d/infer {vid,question}
D. 接线：serve_vllm.py /chat 检测 volume_vids → 转发 8200；App.jsx handleSend 带 volume_vids
E. 之后：同套流程接 Photon
```
