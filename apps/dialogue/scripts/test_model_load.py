#!/usr/bin/env python3
"""
测试脚本：验证两个模型是否能正确加载和推理
"""

import sys
import torch
from PIL import Image
import numpy as np
import os, sys
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.abspath(os.path.join(_SCRIPT_DIR, "..", "backend"))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from model_config import AVAILABLE_MODELS

def test_model(model_name):
    """测试单个模型的加载和基本推理"""
    print(f"\n{'='*60}")
    print(f"测试模型: {model_name}")
    print(f"{'='*60}")
    
    config = AVAILABLE_MODELS[model_name]
    print(f"模型路径: {config.path}")
    print(f"数据类型: {config.dtype}")
    print(f"设备: {config.device}")
    
    try:
        if model_name == "Qwen3VL":
            print("\n[1/3] 加载 Qwen3VL 模型...")
            from transformers import Qwen3VLForConditionalGeneration, AutoProcessor
            
            model = Qwen3VLForConditionalGeneration.from_pretrained(
                config.path,
                trust_remote_code=True,
                torch_dtype=config.dtype,
                device_map=config.device,
                _attn_implementation="flash_attention_2"  # 可选，加快推理
            ).eval()
            print(f"✓ 模型加载成功")
            print(f"  模型参数: {sum(p.numel() for p in model.parameters()):,}")
            
            print("\n[2/3] 加载 Processor...")
            processor = AutoProcessor.from_pretrained(config.path, trust_remote_code=True)
            print(f"✓ Processor 加载成功")
            
            print("\n[3/3] 测试推理...")
            # 创建简单测试图像
            test_image = Image.new('RGB', (256, 256), color='red')
            test_prompt = "这是什么颜色?"
            
            messages = [
                {
                    "role": "user",
                    "content": [
                        {"type": "image", "image": test_image},
                        {"type": "text", "text": test_prompt}
                    ]
                }
            ]
            
            inputs = processor.apply_chat_template(
                messages,
                tokenize=True,
                add_generation_prompt=True,
                return_dict=True,
                return_tensors="pt"
            )
            inputs = inputs.to(model.device)
            
            generated_ids = model.generate(
                **inputs,
                max_new_tokens=128,
                temperature=0.7
            )
            
            generated_ids_trimmed = [
                out_ids[len(in_ids):] for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
            ]
            
            output_text = processor.batch_decode(
                generated_ids_trimmed,
                skip_special_tokens=True,
                clean_up_tokenization_spaces=False
            )
            
            print(f"✓ 推理成功")
            print(f"  输出: {output_text[0][:100]}...")
            
        else:  # 9G4B-V-Med
            print("\n[1/2] 加载 9G4B-V-Med 模型...")
            from transformers import AutoTokenizer, AutoModel
            
            tokenizer = AutoTokenizer.from_pretrained(config.path, trust_remote_code=True)
            print(f"✓ Tokenizer 加载成功")
            
            model = AutoModel.from_pretrained(
                config.path,
                trust_remote_code=True,
                torch_dtype=config.dtype
            ).to(config.device).eval()
            print(f"✓ 模型加载成功")
            print(f"  模型参数: {sum(p.numel() for p in model.parameters()):,}")
            
            print("\n[2/2] 测试推理...")
            # 这里简化测试，实际推理需要特定格式
            print(f"✓ 模型加载验证通过 (完整推理需要在服务中测试)")
            
        print(f"\n✓ {model_name} 测试通过！\n")
        return True
        
    except Exception as e:
        print(f"\n✗ {model_name} 加载失败！")
        print(f"错误信息: {str(e)}")
        import traceback
        traceback.print_exc()
        return False

def main():
    print("\n" + "="*60)
    print("模型加载测试")
    print("="*60)
    
    results = {}
    for model_name in AVAILABLE_MODELS.keys():
        results[model_name] = test_model(model_name)
    
    print("\n" + "="*60)
    print("测试总结")
    print("="*60)
    for model_name, success in results.items():
        status = "✓ 通过" if success else "✗ 失败"
        print(f"{model_name}: {status}")
    
    all_success = all(results.values())
    if all_success:
        print("\n✓ 所有模型加载测试通过！可以启动服务了。")
        sys.exit(0)
    else:
        print("\n✗ 部分模型加载失败。请检查配置和环境。")
        sys.exit(1)

if __name__ == "__main__":
    main()
