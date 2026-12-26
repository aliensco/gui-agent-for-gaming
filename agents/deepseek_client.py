"""DeepSeek 官方端点。只在显式选择付费模式时读密钥，不跟随重定向。"""

import json
import os
import time
from base64 import b64encode
from collections.abc import Callable
from http.client import HTTPException
from pathlib import Path
from urllib import error, request

import yaml

from .budget import MAX_OUTPUT, Budget, ledger_path

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://api.deepseek.com"


class APIError(RuntimeError):
    pass


def read_key(root=ROOT, home=None):
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    env = root / ".env"
    if env.is_file():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "DEEPSEEK_API_KEY" and value.strip():
                return value.strip().strip("\"'")
    source = (home or Path.home()) / ".dsh" / ".credentials.yaml"
    if source.is_file():
        try:
            key = yaml.safe_load(source.read_text(encoding="utf-8-sig"))["refs"]["DEEPSEEK_API_KEY"]
            if isinstance(key, str) and key.strip():
                return key.strip()
        except (yaml.YAMLError, TypeError, KeyError, UnicodeError):
            pass
    raise APIError("未找到 DEEPSEEK_API_KEY，请检查环境变量或仓库根目录 .env")


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def official(path, key, body=None, timeout=15):
    if path not in ("/models", "/chat/completions"):
        raise APIError("端点未开放")
    try:
        req = request.Request(
            BASE + path,
            data=json.dumps(body).encode() if body else None,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        with request.build_opener(NoRedirect).open(req, timeout=timeout) as resp:
            return json.load(resp)
    except error.HTTPError as exc:
        exc.close()
        raise APIError(f"DeepSeek HTTP {exc.code}，请检查 API 密钥、余额和请求格式") from None
    except (OSError, ValueError, HTTPException) as exc:
        raise APIError(f"DeepSeek 通信失败 {type(exc).__name__}") from None


def request_body(model: str, role: str, skill: str, frame_png: Path, task: str) -> dict:
    mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(
        frame_png.suffix.lower()
    )
    if not mime:
        raise APIError("需要 PNG 或 JPEG 图像")
    image = b64encode(frame_png.read_bytes()).decode("ascii")
    return {
        "model": model,
        "thinking": {"type": "disabled"},
        "response_format": {"type": "json_object"},
        "max_tokens": MAX_OUTPUT,
        "messages": [
            {"role": "system", "content": role + "\n" + skill},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": task},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64," + image}},
                ],
            },
        ],
    }


def complete(body: dict, transport: Callable[[dict], dict]) -> str:
    return transport(body)["choices"][0]["message"]["content"]


class DeepSeek:
    def __init__(self, model, timeout, *, key=None, budget=None, send=official):
        if model != "deepseek-flash":
            raise APIError("预算仅支持 deepseek-flash")
        self.model = model
        self.timeout = timeout
        self.key = key or read_key()
        self.send = send
        self.budget = budget or Budget(ledger_path())

    def preflight(self):
        models = self.send("/models", self.key, timeout=self.timeout)
        if self.model not in [x["id"] for x in models["data"]]:
            raise APIError("当前账户的模型列表不包含 deepseek-flash")

    def ask(self, role, system, skill, path, context):
        body = request_body(
            self.model, system, skill, path, json.dumps(context, ensure_ascii=False)
        )
        ref = self.budget.reserve()
        start = time.monotonic()
        data = self.send("/chat/completions", self.key, body, timeout=self.timeout)
        usage = data["usage"]
        amount = self.budget.settle(ref, usage)
        choice = data["choices"][0]
        if choice.get("finish_reason") != "stop":
            raise APIError("模型输出未完整结束")
        return choice["message"]["content"], dict(
            model=self.model,
            elapsed_ms=round(1000 * (time.monotonic() - start)),
            prompt_tokens=usage["prompt_tokens"],
            completion_tokens=usage["completion_tokens"],
            cost_micro_cny=amount,
        )
