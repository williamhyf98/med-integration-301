# ⚠️ 模型对接指南：Qwen3VL vs 9G-V-Med

## 📊 核心差异对比

### 1️⃣ **模型加载方式不同**

| 方面 | Qwen3VL | 9G4B-V-Med |
|------|---------|-----------|
| **加载类** | `Qwen3VLForConditionalGeneration` | `AutoModel` |
| **处理器** | `AutoProcessor` | `AutoTokenizer` |
| **初始化** | `device_map=auto` | `.to(device)` |
| **注意力实现** | 支持 `flash_attention_2` | 取决于模型实现 |

### 2️⃣ **推理接口完全不同**

**Qwen3VL:**
```python
# 第一步：构造消息
messages = [{
    "role": "user",
    "content": [
        {"type": "image", "image": pil_image},
        {"type": "text", "text": "分析这张图"}
    ]
}]

# 第二步：Processor 处理
inputs = processor.apply_chat_template(
    messages,
    tokenize=True,
    add_generation_prompt=True,
    return_dict=True,
    return_tensors="pt"
)

# 第三步：生成
outputs = model.generate(**inputs, max_new_tokens=128)

# 第四步：解码
response = processor.batch_decode(outputs, skip_special_tokens=True)
```

**9G4B-V-Med:**
```python
# 第一步：构造消息（列表格式）
msgs = [{
    "role": "user",
    "content": [pil_image1, pil_image2, "分析这些图"]
}]

# 第二步：直接推理
response = model.chat(
    msgs=msgs,
    image=None,  # 图片已在 content 中
    tokenizer=tokenizer,
    max_new_tokens=128
)
```

### 3️⃣ **环境依赖**

**Qwen3VL 需要的版本:**
- `transformers >= 4.57.0` (推荐最新版本)
- 官方建议从源码安装最新的 transformers
- 支持 `flash_attention_2` 加速

**9G4B-V-Med:**
- `transformers >= 4.30.0`
- 依赖模型内置的 trust_remote_code

**当前环境:**
```
✓ Python: 3.11.14
✓ transformers: 4.56.0 (接近 Qwen3VL 要求)
✓ torch: 可推理（需检查版本）
```

---

## ⚙️ 修改了哪些代码

### ✏️ **修改 1: model_config.py**
新增 Qwen3VL 配置：
```python
"Qwen3VL": ModelConfig(
    name="Qwen3VL",
    path="/local_data/work/VLMEvalkit/models/Qwen3-VL-4B-Instruct/",
    dtype=torch.bfloat16,
    device="cuda"
)
```

### ✏️ **修改 2: serve.py - load_model() 函数**
新增条件加载逻辑，区分两种模型：
- Qwen3VL 使用 `Qwen3VLForConditionalGeneration + AutoProcessor`
- 9G4B-V-Med 使用 `AutoModel + AutoTokenizer`

### ✏️ **修改 3: serve.py - /chat 接口**
在推理部分添加条件判断：

**If model == "Qwen3VL":**
1. 构造标准的消息格式 (dict with image/text content)
2. 使用 processor.apply_chat_template() 处理
3. 调用 model.generate()
4. 用 processor.batch_decode() 解码

**Else (9G4B-V-Med):**
1. 构造列表格式消息
2. 直接调用 model.chat()

### ✏️ **修改 4: App.jsx**
前端现在使用 'Qwen3VL' 作为默认模型（可改回 '9G4B-V-Med'）

---

## 🔄 Qwen3VL 特殊考虑

### 问题 1: 推理接口差异
✅ **已解决** - serve.py 中已添加 if/else 判断，根据模型名称选择不同推理方式

### 问题 2: 消息格式不同
✅ **已解决** - Qwen3VL 用标准 Transformers 格式，自动处理

### 问题 3: 依赖版本
⚠️ **需注意** - 当前 transformers 版本 4.56.0
- 官方建议 >= 4.57.0
- 建议升级: `pip install --upgrade transformers`
- 可选: `pip install git+https://github.com/huggingface/transformers`

### 问题 4: 内存上下文管理
- Qwen3VL: 不使用 session_context（每次独立推理）
- 9G4B-V-Med: 维持 session_context 用于多轮对话
✅ 已在代码中分别处理

---

## 🚀 下一步操作

### 1. 更新 transformers（可选但推荐）
```bash
pip install --upgrade transformers
```

### 2. 测试模型加载
```bash
python test_model_load.py
```

### 3. 启动服务
```bash
python serve.py
```

### 4. 测试推理 (打开浏览器)
```
http://localhost:8000/docs
```
或启动前端：
```bash
cd g9v_med && npm run dev -- --host
```

---

## ⚠️ 常见问题排查

### Q: 报错 "Qwen3VLForConditionalGeneration not found"
**A:** transformers 版本太低，升级到最新版本
```bash
pip install --upgrade transformers
```

### Q: 推理时报错 "device mismatch"  
**A:** 检查 model_config.py 中的 device 设置，确保与可用的 GPU 匹配
```python
device="cuda:0"  # 改为 "cuda:1" 等
```

### Q: Qwen3VL 推理很慢
**A:** 启用 flash_attention_2（如果环境支持）
```python
# 在 serve.py 中修改
model = Qwen3VLForConditionalGeneration.from_pretrained(
    config.path,
    attn_implementation="flash_attention_2",  # 添加这行
    ...
)
```

### Q: 能否只用其中一个模型？
**A:** 可以，注释 model_config.py 中不需要的模型即可

---

## 📝 文件修改清单

- ✅ `model_config.py` - 新增 Qwen3VL 配置
- ✅ `serve.py` - 新增导入 + 修改 load_model() + 修改推理逻辑
- ✅ `g9v_med/src/App.jsx` - 改为使用 Qwen3VL
- ✅ `test_model_load.py` - 新建测试脚本
- ✅ `check_model_paths.py` - 新建路径检查脚本
