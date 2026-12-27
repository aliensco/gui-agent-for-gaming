"""复算已保存的只读观测和模型用量，不访问外部服务。"""

import argparse
import hashlib
import json
from pathlib import Path

from ark.connection import BILI, CN, decode_png


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify(root):
    root = Path(root)

    def load(name):
        return json.loads((root / name).read_text(encoding="utf-8-sig"))

    machine = load("device.json")
    cloud = load("cloud.json")
    record = load("recognition.json")
    observations = [
        json.loads(line)
        for line in (root / "boot/records.jsonl").read_text(encoding="utf-8-sig").splitlines()
    ]
    require(cloud["ok"] is True and cloud["model"] == record["model"], "预检与调用的模型不一致")
    package = machine["active"]
    require(package in (CN, BILI) and package in machine["installed"], "设备上未确认当前游戏")
    seen = set()
    last = -1
    require(len(observations) >= 2, "至少需要两帧")
    for idx, frame in enumerate(observations, 1):
        require(frame["source"] == "adb-readonly" and frame["package"] == package, "记录来源错误")
        require(frame["t_ms"] >= last and frame["frame_id"] == idx, "帧序号或时间异常")
        require(frame["image"] == f"capture-{idx:05}.png", "图片名称不符")
        last = frame["t_ms"]
        png = (root / "boot" / frame["image"]).read_bytes()
        digest = hashlib.sha256(png).hexdigest()
        require(digest == frame["sha256"], "记录摘要与实际图像不一致")
        require(frame["size"] == machine["size"] == list(decode_png(png).shape[1::-1]), "尺寸不符")
        seen.add(digest)
    require(record["image_sha256"] in seen, "请求摘要未出现在本机记录")
    usage = record["roles"]["screen"]["usage"]
    require(
        record["purpose"] == "screen-classification"
        and record["calls"] == 1
        and record["actions"] == 0
        and usage["model"] == cloud["model"],
        "只读请求记录不一致",
    )
    require(
        usage["prompt_tokens"] * 2 + usage["completion_tokens"] * 8
        == usage["cost_micro_cny"]
        == record["cost_micro_cny"],
        "费用上界计算不符",
    )
    require(
        record["result"]["phase"] == "agreement" and record["result"]["can_deploy"] is False,
        "模型结果与启动页复核标签不符",
    )
    return dict(
        ok=True,
        model=cloud["model"],
        package=package,
        version=machine["installed"][package],
        samples=len(observations),
        distinct=len(seen),
        phase=record["result"]["phase"],
        calls=record["calls"],
        actions=record["actions"],
        battle_verified=False,
        note="只核对随包数据内部一致性，不构成战斗、通关或服务端签名证明。",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", default="runs/ark-check")
    print(json.dumps(verify(parser.parse_args().folder), indent=2, ensure_ascii=False))
