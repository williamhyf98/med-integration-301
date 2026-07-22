#!/bin/bash
# 快速验证脚本 - 检查所有模型对接是否就绪

echo "========================================"
echo "🔍 模型切换验证"
echo "========================================"

echo ""
echo "1️⃣  检查 Python 环境..."
python --version
echo "   ✓ 环境就绪"

echo ""
echo "2️⃣  检查 transformers 版本..."
python -c "import transformers; print(f'   ✓ transformers {transformers.__version__}')"

echo ""
echo "3️⃣  检查模型配置..."
python -c "
from model_config import AVAILABLE_MODELS
print('   ✓ 已注册的模型:')
for name, config in AVAILABLE_MODELS.items():
    from pathlib import Path
    exists = '✓' if Path(config.path).exists() else '✗'
    print(f'     {exists} {name:15s} -> {config.path}')
"

echo ""
echo "4️⃣  检查 serve.py 语法..."
python -m py_compile serve.py 2>/dev/null && echo "   ✓ 语法检查通过" || echo "   ✗ 语法有误"

echo ""
echo "5️⃣  检查关键依赖..."
python -c "
try:
    from transformers import (
        Qwen3VLForConditionalGeneration,
        AutoProcessor,
        AutoTokenizer,
        AutoModel
    )
    print('   ✓ 所有必需的导入可用')
except ImportError as e:
    print(f'   ✗ 导入失败: {e}')
"

echo ""
echo "========================================"
echo "📋 修改摘要"
echo "========================================"
echo ""
echo "✅ 已修改的文件:"
echo "   1. model_config.py"
echo "      - 新增 Qwen3VL 模型配置"
echo "      - 路径: /local_data/work/VLMEvalkit/models/Qwen3-VL-4B-Instruct/"
echo ""
echo "   2. serve.py"
echo "      - 添加 Qwen3VLForConditionalGeneration 和 AutoProcessor 导入"
echo "      - 修改 load_model() 支持两种模型加载方式"
echo "      - 修改 /chat 接口支持两种模型推理方式"
echo ""
echo "   3. g9v_med/src/App.jsx"
echo "      - 前端默认模型改为 'Qwen3VL'"
echo ""
echo "   4. test_model_load.py (新建)"
echo "      - 完整的模型加载测试脚本"
echo ""
echo "   5. check_model_paths.py (新建)"
echo "      - 快速路径检查脚本"
echo ""

echo "========================================"
echo "🚀 启动步骤"
echo "========================================"
echo ""
echo "后端:"
echo "  python serve.py"
echo ""
echo "前端:"
echo "  cd g9v_med && npm run dev -- --host"
echo ""
echo "API 文档:"
echo "  http://localhost:8000/docs"
echo ""
echo "========================================"
