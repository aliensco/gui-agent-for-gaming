"""A 的请求构造器。框架不发送网络请求，transport 由接入方提供。"""

from base64 import b64encode
from collections.abc import Callable
from pathlib import Path


def request_body(model: str, role: str, skill: str, frame_png: Path, task: str) -> dict:
    image = b64encode(frame_png.read_bytes()).decode("ascii")
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": role + "\n" + skill},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": task},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image}},
                ],
            },
        ],
    }


def complete(body: dict, transport: Callable[[dict], dict]) -> str:
    """正式 transport 负责认证、超时、用量统计。不要记录原始 base64 或密钥。"""
    return transport(body)["choices"][0]["message"]["content"]
