# 快速启动指南

## 🚀 5分钟快速启动

### 前置条件
✅ 环境已准备好（transformers 已升级, accelerate 已安装）

---

## 方式 1: 启动完整系统

### 第一个终端 - 启动后端
```bash
cd /local_data/huojianfan/med-integration-301
python serve.py
```

预期输出:
```
INFO:     Uvicorn running on http://0.0.0.0:8000
```

### 第二个终端 - 启动前端
```bash
cd /local_data/huojianfan/med-integration-301/g9v_med
npm run dev -- --host
```

预期输出:
```
VITE v5.x.x ready in xxx ms
```

### 访问应用
- **Web UI**: http://localhost:5173
- **API 文档**: http://localhost:8000/docs

---

## 方式 2: 测试 Qwen3VL

### 运行单轮和多轮对话测试
```bash
cd /local_data/huojianfan/med-integration-301
python test_qwen3vl.py
```

### 查看测试结果
```bash
cat qwen3vl_final_test.log
```

---

## 常用命令

### 检查 transformers 版本
```bash
python -c "import transformers; print(transformers.__version__)"
```

### 检查 GPU 环境
```bash
python -c "
import torch
print(f'GPU 可用: {torch.cuda.is_available()}')
print(f'GPU 数量: {torch.cuda.device_count()}')
for i in range(torch.cuda.device_count()):
    print(f'GPU {i}: {torch.cuda.get_device_name(i)}')
"
```

### 检查注册的模型
```bash
python -c "
from model_config import AVAILABLE_MODELS
for name in AVAILABLE_MODELS:
    print(f'✓ {name}')
"
```

---

## 模型切换

### 在 App.jsx 中选择模型

**使用 Qwen3VL** (当前):
```javascript
formData.append('model', 'Qwen3VL');
```

**使用 9G4B-V-Med**:
```javascript
formData.append('model', '9G4B-V-Med');
```

---

## 💾 环境备份

### 查看已有的备份
```bash
ls -lh Med_demo_backup_*.yml
```

### 恢复备份
```bash
# 删除当前环境
conda env remove -n Med_demo

# 从备份恢复
conda env create -f Med_demo_backup_20260126_XXXXXX.yml

# 激活环境
conda activate Med_demo
```

---

## 🔧 故障排查

### 问题 1: 找不到 Qwen3VLForConditionalGeneration

```bash
# 解决: 升级 transformers
pip install --upgrade transformers
```

### 问题 2: accelerate 相关错误

```bash
# 解决: 安装 accelerate
pip install accelerate
```

### 问题 3: GPU 显存不足

```bash
# 使用 CPU 推理（在 model_config.py 中修改）
device="cpu"
```

### 问题 4: 多轮对话出错

检查 `serve.py` 中的消息格式是否正确:
```python
# 必须是列表格式
{"role": "user", "content": [{"type": "text", "text": "问题"}]}
```

---

## 📊 测试结果

当前环境状态:
- ✅ transformers: 4.57.6
- ✅ accelerate: 1.12.0
- ✅ PyTorch: 2.x
- ✅ CUDA: 可用 (GPU: A800)
- ✅ Qwen3VL: 已测试通过
- ✅ 多轮对话: 已支持

---

## 下一步

1. 启动系统并测试
2. 上传医学图像进行分析
3. 进行多轮医学咨询对话
4. 可选: 切换到 9G4B-V-Med 模型对比效果

祝你使用愉快！🎉
