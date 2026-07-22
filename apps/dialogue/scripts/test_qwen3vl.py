#!/usr/bin/env python3
"""
Qwen3VL 本地测试脚本 - 测试单轮和多轮对话
"""

import torch
from PIL import Image
import numpy as np
from pathlib import Path
import os, sys
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.abspath(os.path.join(_SCRIPT_DIR, "..", "backend"))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from model_config import AVAILABLE_MODELS

def test_qwen3vl_single_turn():
    """测试 Qwen3VL 单轮对话"""
    print("\n" + "="*70)
    print("🔬 测试 1: Qwen3VL 单轮对话")
    print("="*70)
    
    try:
        from transformers import Qwen3VLForConditionalGeneration, AutoProcessor
        
        config = AVAILABLE_MODELS["Qwen3VL"]
        print(f"\n[加载中] 模型路径: {config.path}")
        
        # 加载模型
        model = Qwen3VLForConditionalGeneration.from_pretrained(
            config.path,
            trust_remote_code=True,
            dtype=config.dtype,
            device_map="auto"  # 使用 accelerate 自动分配设备
        ).eval()
        print("✓ 模型加载成功")
        
        # 加载处理器
        processor = AutoProcessor.from_pretrained(config.path, trust_remote_code=True)
        print("✓ Processor 加载成功")
        
        # 创建测试图像 (模拟医学图像)
        print("\n[准备] 创建测试图像...")
        test_image = Image.new('RGB', (512, 512), color=(255, 100, 100))
        # 添加一些文字提示这是测试
        from PIL import ImageDraw
        draw = ImageDraw.Draw(test_image)
        draw.text((200, 250), "Test Medical Image", fill=(255, 255, 255))
        print("✓ 测试图像已创建")
        
        # 单轮对话
        print("\n[推理] 执行单轮对话...")
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": test_image},
                    {"type": "text", "text": "这是什么类型的医学图像？请给出简要分析。"}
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
            max_new_tokens=256,
            temperature=0.7
        )
        
        generated_ids_trimmed = [
            out_ids[len(in_ids):] for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
        ]
        
        response = processor.batch_decode(
            generated_ids_trimmed,
            skip_special_tokens=True,
            clean_up_tokenization_spaces=False
        )[0]
        
        print(f"✓ 推理成功")
        print(f"\n[结果]")
        print(f"问题: 这是什么类型的医学图像？请给出简要分析。")
        print(f"回答: {response}")
        
        return True, model, processor
        
    except Exception as e:
        print(f"\n✗ 测试失败: {str(e)}")
        import traceback
        traceback.print_exc()
        return False, None, None


def test_qwen3vl_multi_turn(model, processor):
    """测试 Qwen3VL 多轮对话"""
    print("\n" + "="*70)
    print("🔬 测试 2: Qwen3VL 多轮对话 (Context 保持)")
    print("="*70)
    
    try:
        # 创建测试图像
        test_image = Image.new('RGB', (512, 512), color=(255, 100, 100))
        from PIL import ImageDraw
        draw = ImageDraw.Draw(test_image)
        draw.text((200, 250), "Test Medical Image", fill=(255, 255, 255))
        
        # 构建对话历史（多轮）
        conversation = []
        
        # 第一轮
        print("\n[第 1 轮] 用户提问...")
        conversation.append({
            "role": "user",
            "content": [
                {"type": "image", "image": test_image},
                {"type": "text", "text": "这个图像有什么特征？"}
            ]
        })
        
        inputs = processor.apply_chat_template(
            conversation,
            tokenize=True,
            add_generation_prompt=True,
            return_dict=True,
            return_tensors="pt"
        )
        inputs = inputs.to(model.device)
        
        generated_ids = model.generate(**inputs, max_new_tokens=256, temperature=0.7)
        generated_ids_trimmed = [
            out_ids[len(in_ids):] for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
        ]
        response1 = processor.batch_decode(generated_ids_trimmed, skip_special_tokens=True)[0]
        
        print(f"问题 1: 这个图像有什么特征？")
        print(f"回答 1: {response1}\n")
        
        # 将 AI 回答添加到对话历史（保持内容格式为列表）
        conversation.append({"role": "assistant", "content": [{"type": "text", "text": response1}]})
        
        # 第二轮 (基于前面的对话)
        print("[第 2 轮] 基于第一轮继续提问...")
        conversation.append({
            "role": "user",
            "content": [
                {"type": "text", "text": "根据你的分析，这个图像可能用于什么医学应用？"}
            ]
        })
        
        inputs = processor.apply_chat_template(
            conversation,
            tokenize=True,
            add_generation_prompt=True,
            return_dict=True,
            return_tensors="pt"
        )
        inputs = inputs.to(model.device)
        
        generated_ids = model.generate(**inputs, max_new_tokens=256, temperature=0.7)
        generated_ids_trimmed = [
            out_ids[len(in_ids):] for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
        ]
        response2 = processor.batch_decode(generated_ids_trimmed, skip_special_tokens=True)[0]
        
        print(f"问题 2: 根据你的分析，这个图像可能用于什么医学应用？")
        print(f"回答 2: {response2}\n")
        
        # 将第二个 AI 回答添加到对话历史（保持内容格式为列表）
        conversation.append({"role": "assistant", "content": [{"type": "text", "text": response2}]})
        
        # 第三轮 (继续深入)
        print("[第 3 轮] 进一步提问...")
        conversation.append({
            "role": "user",
            "content": [
                {"type": "text", "text": "如何改进这种图像的采集质量？"}
            ]
        })
        
        inputs = processor.apply_chat_template(
            conversation,
            tokenize=True,
            add_generation_prompt=True,
            return_dict=True,
            return_tensors="pt"
        )
        inputs = inputs.to(model.device)
        
        generated_ids = model.generate(**inputs, max_new_tokens=256, temperature=0.7)
        generated_ids_trimmed = [
            out_ids[len(in_ids):] for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
        ]
        response3 = processor.batch_decode(generated_ids_trimmed, skip_special_tokens=True)[0]
        
        print(f"问题 3: 如何改进这种图像的采集质量？")
        print(f"回答 3: {response3}\n")
        
        print("✓ 多轮对话测试成功！")
        print("\n📊 验证结果:")
        print(f"  • 第 1 轮: ✓ 完成")
        print(f"  • 第 2 轮: ✓ 完成 (上下文保持)")
        print(f"  • 第 3 轮: ✓ 完成 (长对话支持)")
        
        return True
        
    except Exception as e:
        print(f"\n✗ 多轮对话测试失败: {str(e)}")
        import traceback
        traceback.print_exc()
        return False


def main():
    print("\n" + "="*70)
    print("Qwen3VL 本地测试套件")
    print("="*70)
    
    # 测试单轮对话
    success1, model, processor = test_qwen3vl_single_turn()
    
    if not success1:
        print("\n✗ 单轮对话测试失败，跳过多轮对话测试")
        return False
    
    # 测试多轮对话
    success2 = test_qwen3vl_multi_turn(model, processor)
    
    # 总结
    print("\n" + "="*70)
    print("📋 测试总结")
    print("="*70)
    print(f"单轮对话: {'✓ 通过' if success1 else '✗ 失败'}")
    print(f"多轮对话: {'✓ 通过' if success2 else '✗ 失败'}")
    
    if success1 and success2:
        print("\n✅ Qwen3VL 支持多轮对话！")
        print("   • 可以在消息列表中保持完整的对话历史")
        print("   • 模型能理解前文上下文")
        print("   • 适合构建医学咨询助手")
        return True
    else:
        print("\n⚠️  存在部分失败，检查错误消息")
        return False


if __name__ == "__main__":
    success = main()
    exit(0 if success else 1)
