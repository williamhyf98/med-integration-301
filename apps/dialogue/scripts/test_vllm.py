"""
Qwen3.5 vLLM 调用示例（参考官方文档风格）：
https://modelscope.cn/models/Qwen/Qwen3.5-9B
"""

from openai import OpenAI

client = OpenAI(
    api_key="EMPTY",
    base_url="http://localhost:8000/v1",
)

# 也可换成："/local_data/work/MedEvalKit/Med_model/qwen3.5-9B-stage1-0323"
MODEL_NAME = "/local_data/work/MedEvalKit/Med_model/qwen3.5-9B-stage1-0323"


def run_text_demo():
    messages = [{"role": "user", "content": 'Type "I love Qwen3.5" backwards'}]

    # Thinking 模式（默认，不传 enable_thinking=False）
    resp_think = client.chat.completions.create(
        model=MODEL_NAME,
        messages=messages,
        max_tokens=32768,
        temperature=1.0,
        top_p=0.95,
        presence_penalty=1.5,
        extra_body={
            "top_k": 20,
            "min_p": 0.0,
        },
    )
    print("=== Thinking ===")
    print(resp_think.choices[0].message)

    # Instruct / 非思考模式
    resp_no_think = client.chat.completions.create(
        model=MODEL_NAME,
        messages=messages,
        max_tokens=32768,
        temperature=0.7,
        top_p=0.8,
        presence_penalty=1.5,
        extra_body={
            "top_k": 20,
            "min_p": 0.0,
            "chat_template_kwargs": {"enable_thinking": False},
        },
    )
    print("=== No Thinking ===")
    print(resp_no_think.choices[0].message)


def run_vision_demo():
    messages = [
        {
            "role": "user",
            "content": [
                {
                    "type": "image_url",
                    "image_url": {
                        "url": "https://qianwen-res.oss-accelerate.aliyuncs.com/Qwen3.5/demo/RealWorld/RealWorld-04.png"
                    },
                },
                {
                    "type": "text",
                    "text": "Where is this?",
                },
            ],
        }
    ]

    resp = client.chat.completions.create(
        model=MODEL_NAME,
        messages=messages,
        max_tokens=32768,
        temperature=0.7,
        top_p=0.8,
        presence_penalty=1.5,
        extra_body={
            "top_k": 20,
            "min_p": 0.0,
            "chat_template_kwargs": {"enable_thinking": False},
        },
    )
    print("=== Vision (No Thinking) ===")
    print(resp.choices[0].message)


if __name__ == "__main__":
    run_text_demo()
    run_vision_demo()
