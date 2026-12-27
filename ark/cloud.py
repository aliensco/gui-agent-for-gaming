"""只按用户指定路径读密钥，不打印原文，不继承给子进程。"""

import re
from pathlib import Path

from agents.deepseek_client import APIError, DeepSeek
from ark.brain import MODEL


def read_local(path: Path):
    try:
        data = path.read_bytes()
        encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        text = data.decode(encoding, errors="ignore")
    except OSError:
        raise APIError("密钥文件不可读") from None
    match = set(re.findall(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}", text))
    if len(match) != 1:
        raise APIError("密钥文件中未找到唯一的 DeepSeek 密钥")
    return match.pop()


def client_for(path=None, timeout=15):
    return DeepSeek(MODEL, timeout, key=read_local(path)) if path is not None else None
