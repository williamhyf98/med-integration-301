#!/usr/bin/env python3
"""
快速检查脚本：验证 Qwen3VL 路径和模型结构
"""

from pathlib import Path
import json

# 检查 Qwen3VL 模型路径
qwen_path = Path("/local_data/work/VLMEvalkit/models/Qwen3-VL-4B-Instruct")

print("="*70)
print("Qwen3VL 模型检查")
print("="*70)

print(f"\n✓ 模型路径: {qwen_path}")
print(f"✓ 路径存在: {qwen_path.exists()}")

if qwen_path.exists():
    print(f"\n模型目录结构:")
    important_files = [
        "config.json",
        "tokenizer.json",
        "preprocessor_config.json",
        "model-00001-of-00002.safetensors",
        "model-00002-of-00002.safetensors",
    ]
    
    for file in important_files:
        file_path = qwen_path / file
        if file_path.exists():
            size = file_path.stat().st_size / (1024**3)  # GB
            print(f"  ✓ {file:40s} ({size:.2f} GB)")
        else:
            print(f"  ✗ {file:40s} (缺失)")
    
    # 检查 config.json
    config_path = qwen_path / "config.json"
    if config_path.exists():
        with open(config_path) as f:
            config = json.load(f)
            print(f"\n模型配置:")
            print(f"  • 模型类型: {config.get('model_type', 'unknown')}")
            print(f"  • 架构: {config.get('architectures', ['unknown'])[0]}")
            if 'text_config' in config:
                text_config = config['text_config']
                print(f"  • 隐藏层大小: {text_config.get('hidden_size', 'unknown')}")
                print(f"  • 注意力头数: {text_config.get('num_attention_heads', 'unknown')}")
            print(f"  • 最大位置嵌入: {config.get('text_config', {}).get('max_position_embeddings', 'unknown')}")

print("\n" + "="*70)
print("FM9G4B-V 模型检查")
print("="*70)

fm_path = Path("/local_data/medical/models/instruction_text_fundus_dermoscopy")
print(f"\n✓ 模型路径: {fm_path}")
print(f"✓ 路径存在: {fm_path.exists()}")

if fm_path.exists():
    print(f"\n模型目录结构:")
    important_files = [
        "config.json",
        "tokenization_minicpmv_fast.py",
        "modeling_minicpmv.py",
        "model-00001-of-00002.safetensors",
        "model-00002-of-00002.safetensors",
    ]
    
    for file in important_files:
        file_path = fm_path / file
        if file_path.exists():
            if file.endswith('.safetensors'):
                size = file_path.stat().st_size / (1024**3)
                print(f"  ✓ {file:40s} ({size:.2f} GB)")
            else:
                print(f"  ✓ {file}")
        else:
            print(f"  ✗ {file:40s} (缺失)")

print("\n" + "="*70)
print("总结")
print("="*70)
print("""
关键差异：

1. 模型架构
   • Qwen3VL: Qwen3VLForConditionalGeneration (标准 Transformers)
   • 9G4B-V-Med: AutoModel (custom 模型)

2. 推理接口
   • Qwen3VL: 
     - 使用 AutoProcessor 处理输入
     - 调用 model.generate()
   • 9G4B-V-Med: 
     - 使用 AutoTokenizer
     - 调用 model.chat()

3. 消息格式
   • Qwen3VL: {"role": "user", "content": [{"type": "image", ...}, {"type": "text", ...}]}
   • 9G4B-V-Med: {"role": "user", "content": [image1, image2, ..., text]}

4. 性能特点
   • Qwen3VL: 4B 参数，更轻量，推理速度快
   • 9G4B-V-Med: 更大模型，精度可能更高，特别优化医学应用
""")
