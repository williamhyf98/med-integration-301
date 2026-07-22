# model_config.py  —  HuggingFace 推理配置

from typing import Dict, List, Optional
import torch


DEFAULT_SAMPLING_INSTRUCT = {
    "temperature": 0.7,
    "top_p": 0.8,
    "top_k": 20,
    "min_p": 0.0,
    "presence_penalty": 1.5,
    "frequency_penalty": 0.0,
    "repetition_penalty": 1.0,
}

# 通用 thinking 默认值（可按模型覆盖）
DEFAULT_SAMPLING_THINK = {
    "temperature": 0.6,
    "top_p": 0.95,
    "top_k": 20,
    "min_p": 0.0,
    "presence_penalty": 0.0,
    "frequency_penalty": 0.0,
    "repetition_penalty": 1.0,
}

# Qwen3.5 官方推荐（vLLM / Chat Completions）
QWEN35_INSTRUCT_PRESET = {
    "temperature": 0.7,
    "top_p": 0.8,
    "top_k": 20,
    "min_p": 0.0,
    "presence_penalty": 1.5,
    "frequency_penalty": 0.0,
    "repetition_penalty": 1.0,
}
QWEN35_THINK_PRESET = {
    "temperature": 1.0,
    "top_p": 0.95,
    "top_k": 20,
    "min_p": 0.0,
    "presence_penalty": 1.5,
    "frequency_penalty": 0.0,
    "repetition_penalty": 1.0,
}

DEFAULT_MAX_TOKENS = 32768
DEFAULT_MAX_TOKENS_THINK = 8192
BENCHMARK_MAX_TOKENS = 81920


class ModelConfig:
    def __init__(
        self,
        name: str,
        path: str,
        dtype=torch.bfloat16,
        device: str = "cuda",
        model_type: str = "qwen",  # qwen / hulumed / legacy
        supports_think: bool = False,
        default_think: bool = False,
        recommended_params_instruct: Optional[Dict[str, float]] = None,
        recommended_params_think: Optional[Dict[str, float]] = None,
        recommended_max_tokens: int = DEFAULT_MAX_TOKENS,
        recommended_max_tokens_think: int = DEFAULT_MAX_TOKENS_THINK,
        benchmark_max_tokens: int = BENCHMARK_MAX_TOKENS,
        # 兼容旧代码中可能读取的字段（当前 HF 路径不使用）
        api_base: str = "http://localhost:8100/v1",
        model_id: Optional[str] = None,
        vllm_args: Optional[List[str]] = None,
    ):
        self.name = name
        self.path = path
        self.dtype = dtype
        self.device = device
        self.model_type = model_type
        self.supports_think = supports_think
        self.default_think = default_think
        self.recommended_params_instruct = {
            **DEFAULT_SAMPLING_INSTRUCT,
            **(recommended_params_instruct or {}),
        }
        self.recommended_params_think = {
            **DEFAULT_SAMPLING_THINK,
            **(recommended_params_think or {}),
        }
        self.recommended_max_tokens = int(recommended_max_tokens)
        self.recommended_max_tokens_think = int(recommended_max_tokens_think)
        self.benchmark_max_tokens = int(benchmark_max_tokens)

        self.api_base = api_base
        self.model_id = model_id or path
        self.vllm_args = vllm_args if vllm_args is not None else []


AVAILABLE_MODELS: Dict[str, ModelConfig] = {
    "G9-V-Med_260320": ModelConfig(
        name="G9-V-Med_260320",
        path="/local_data/work/MedEvalKit/Med_model/qwen3.5vl-0320/qwen3.5vl-0320/qwen3.5-stage2",
        model_type="qwen",
        supports_think=True,
        default_think=False,
        # 0320 在 think 模式下易出现长输出重复，采用更保守采样与长度上限
        recommended_params_think={
            "temperature": 0.5,
            "top_p": 0.88,
            "top_k": 20,
            "min_p": 0.05,
            "presence_penalty": 0.0,
            "frequency_penalty": 0.0,
            "repetition_penalty": 1.1,
        },
        recommended_max_tokens=4096,
        recommended_max_tokens_think=1024,
    ),
    "Qwen3.5-9B": ModelConfig(
        name="Qwen3.5-9B",
        path="/local_data/work/MedEvalKit/Med_model/Qwen3.5-9B",
        model_type="qwen",
        supports_think=True,
        default_think=True,
        recommended_params_instruct=QWEN35_INSTRUCT_PRESET,
        recommended_params_think=QWEN35_THINK_PRESET,
        recommended_max_tokens=4096,
        recommended_max_tokens_think=4096,
    ),
    "Qwen3.5-9B-stage2-20000": ModelConfig(
        name="Qwen3.5-9B-stage2-20000",
        path="/local_data/work/MedEvalKit/Med_model/qwen3.5-9b-stage2-20000",
        model_type="qwen",
        supports_think=True,
        default_think=True,
        recommended_params_instruct=QWEN35_INSTRUCT_PRESET,
        recommended_params_think=QWEN35_THINK_PRESET,
        recommended_max_tokens=32768,
        recommended_max_tokens_think=32768,
    ),
    "G9-V-Med-0320": ModelConfig(
        name="G9-V-Med-0320",
        path="/fast_share/chenchi/swift-train/output/qwen3.5-9b-medical-full-alldata/v1-20260403-193041/checkpoint-4890",
        model_type="qwen",
        supports_think=True,
        default_think=True,
        recommended_params_instruct=QWEN35_INSTRUCT_PRESET,
        recommended_params_think=QWEN35_THINK_PRESET,
        recommended_max_tokens=32768,
        recommended_max_tokens_think=32768,
    ),
    "Qwen3.5-9B-stage1-0323": ModelConfig(
        name="Qwen3.5-9B-stage1-0323",
        path="/local_data/work/MedEvalKit/Med_model/qwen3.5-9B-stage1-0323",
        model_type="qwen",
        supports_think=True,
        default_think=True,
        recommended_params_instruct=QWEN35_INSTRUCT_PRESET,
        recommended_params_think=QWEN35_THINK_PRESET,
        recommended_max_tokens=32768,
        recommended_max_tokens_think=32768,
    ),
    "Qwen3.5-4B": ModelConfig(
        name="Qwen3.5-4B",
        path="/local_data/work/MedEvalKit/Med_model/Qwen3.5-4B",
        model_type="qwen",
        supports_think=True,
        default_think=True,
        recommended_params_instruct=QWEN35_INSTRUCT_PRESET,
        recommended_params_think=QWEN35_THINK_PRESET,
        recommended_max_tokens=32768,
        recommended_max_tokens_think=32768,
    ),
    "G9-V-Med_260225": ModelConfig(
        name="G9-V-Med_260225",
        path="/local_data/medical/models/G9-V-Med_260225",
        model_type="qwen",
        supports_think=True,
    ),
    "G9-V-Med-New": ModelConfig(
        name="G9-V-Med-New",
        path="/local_data/medical/models/qwen3vl_I_260126",
        model_type="qwen",
        supports_think=True,
    ),
    "G9-V-Med_260228": ModelConfig(
        name="G9-V-Med_260228",
        path="/local_data/work/MedEvalKit/Med_model/qwen3vl_0303",
        model_type="qwen",
        supports_think=True,
    ),
    "Qwen3VL": ModelConfig(
        name="Qwen3VL",
        path="/local_data/work/VLMEvalkit/models/Qwen3-VL-4B-Instruct/",
        model_type="qwen",
        supports_think=True,
    ),
    "Qwen3-VL-8B": ModelConfig(
        name="Qwen3-VL-8B",
        path="/local_data/medical/models/Qwen3-VL-8B-Instruct",
        model_type="qwen",
        supports_think=True,
        default_think=True,
        recommended_params_instruct=QWEN35_INSTRUCT_PRESET,
        recommended_params_think=QWEN35_THINK_PRESET,
        recommended_max_tokens=32768,
        recommended_max_tokens_think=32768,
    ),
    "Lingshu-32B": ModelConfig(
        name="Lingshu-32B",
        path="/local_data/medical/models/Lingshu-32B",
        model_type="qwen",
        supports_think=True,
    ),
    "9G4B-V-Med": ModelConfig(
        name="9G4B-V-Med",
        path="/local_data/medical/models/instruction_text_fundus_dermoscopy",
        model_type="legacy",
        supports_think=False,
    ),
    "Hulu-Med-4B": ModelConfig(
        name="Hulu-Med-4B",
        path="/local_data/medical/models/Hulu-Med-4B",
        model_type="hulumed",
        supports_think=True,
    ),
    "qwen3.5-9B-0410": ModelConfig(
        name="qwen3.5-9B-0410",
        path="/local_data/work/MedEvalKit/Med_model/20260413",
        model_type="qwen",
        supports_think=True,
        default_think=True,
        recommended_params_instruct=QWEN35_INSTRUCT_PRESET,
        recommended_params_think=QWEN35_THINK_PRESET,
        recommended_max_tokens=32768,
        recommended_max_tokens_think=32768,
    ),
    "G9-V-Med-0417-49000": ModelConfig(
        name="G9-V-Med-0417-49000",
        path="/local_data/work/MedEvalKit/Med_model/0417-49000",
        model_type="qwen",
        supports_think=True,
        default_think=True,
        recommended_params_instruct=QWEN35_INSTRUCT_PRESET,
        recommended_params_think=QWEN35_THINK_PRESET,
        recommended_max_tokens=4096,
        recommended_max_tokens_think=4096,
    ),
}
