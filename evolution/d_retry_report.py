"""核对公开的动作摘录、截图和计数，不使用设备或模型。"""

import csv
import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

import cv2
import numpy as np

from ark.gate_motion import entering
from ark.transfer_report import star_pixels
from ark.winning_line import signature
from evolution.d_rehearsal import replay_sample


def read(path):
    return json.loads(path.read_bytes())


def motion(folder):
    meta = read(folder / "motion.json")
    frames = read(folder / "frames.json")
    lanes, centers = {}, {}
    for lane in meta["lanes"]:
        door = tuple(lane["door"])
        lanes[door] = [tuple(t) for t in lane["cells"]]
        centers[door] = lane["door_px"]
        centers[lanes[door][0]] = lane["adjacent_px"]
    images = []
    for name in meta["views"]:
        if Path(name).name != name or frames[name]["log"] != meta["source"]:
            raise ValueError("门前截图来源不符")
        raw = (folder / name).read_bytes()
        if sha256(raw).hexdigest() != frames[name]["sha256"]:
            raise ValueError("门前截图与索引不符")
        images.append(cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE))
    old, new = meta["t_ms"]
    if not 50 <= new - old <= 650 or len(images) != 2 or any(im is None for im in images):
        raise ValueError("相邻帧缺失或间隔过长")
    return entering(*images, lanes, centers.__getitem__)


def check(folder):
    actions = read(folder / "actions.json")
    teams = read(folder / "teams.json")
    ref = read(folder / "sample/replay.json")
    refs = {ref["log"]: ref}
    half = {(t["seed"], t["size"]) for t in teams.values() if t["banned"]}
    if len(half) != 1 or next(iter(half))[0] is None:
        raise ValueError("禁半组抽样条件不一致")
    victories = {ref["log"]: (ref["stage"], [a["receipt"]["action"] for a in ref["events"]])}
    frames = read(folder / "frames.json")
    matched = replay_sample(folder / "sample")
    with (folder / "trials.csv").open(encoding="utf8", newline="") as f:
        trials = list(csv.DictReader(f))
    counts = defaultdict(lambda: [0, 0, 0])
    seen = set()
    for row in trials:
        key = row["sha256"]
        if key in seen or key not in actions or row["ref"] and row["ref"] not in refs:
            raise ValueError("局号重复或来源缺失")
        seen.add(key)
        team = teams[row["team"]]
        if (
            len(team["gear"]) != 12
            or row["stage"] != team["stage"]
            or team["eligible"] + team["banned"] != team["size"]
            or not 12 <= team["candidates"] <= team["eligible"]
            or row["scope"] not in ("half", "full")
            or team["banned"] != (team["size"] // 2 if row["scope"] == "half" else 0)
        ):
            raise ValueError("队伍或抽禁数不符")
        if len(actions[key]) != int(row["deployments"]) or any(
            a["operator"] not in team["gear"] for a in actions[key]
        ):
            raise ValueError("实落动作与本队不匹配")
        if row["status"] != "有效":
            if row["stars"]:
                raise ValueError("中断局不能填星级")
            continue
        if row["stars"] not in ("0", "2", "3"):
            raise ValueError("星级缺失")
        parent = refs.get(row["ref"])
        if row["variant"].startswith("early"):
            if (
                not parent
                or parent.get("variant") != "base"
                or parent["team"] != row["team"]
                or parent["stars"] == "3"
            ):
                raise ValueError("开局复盘应使用该队未满星的对照")
        elif row["variant"] in ("base", "lanes", "geo") and parent:
            raise ValueError("无记忆组不能带复盘")
        if row["variant"].startswith("win") or "transfer" in row["variant"]:
            if row["ref"] not in victories:
                raise ValueError("引用的演习未达到三星")
            if (parent["team"] == row["team"]) != row["variant"].startswith("win"):
                raise ValueError("同队三星或换队迁移来源不符")
            stage, plan = victories[row["ref"]]
            length = 0
            for a, b in zip(actions[key], plan, strict=False):
                if signature(a) != signature(b):
                    break
                length += 1
            if stage != row["stage"] or length != int(row["followed"]):
                raise ValueError("参考关卡或实际沿用的手数有误")
        if row["stars"] != "0":
            scores = [
                star_pixels(folder / name)["visible"]
                for name, item in frames.items()
                if Path(name).name == name
                and item["log"] == key
                and item["image"].endswith("-settlement.png")
            ]
            if scores != [int(row["stars"])] * 2:
                raise ValueError("结算双帧与登记成绩不一致")
        if row["stars"] == "3":
            victories[key] = (row["stage"], actions[key])
        refs[key] = row
        group = counts[(row["scope"], row["stage"], row["variant"])]
        group[0] += 1
        group[1] += row["stars"] != "0"
        group[2] += row["stars"] == "3"
    if seen != set(actions):
        raise ValueError("多余动作日志")
    for name, item in frames.items():
        if (
            item["log"] not in seen
            or Path(name).name != name
            or sha256((folder / name).read_bytes()).hexdigest() != item["sha256"]
        ):
            raise ValueError("对照截图与索引不符")
    return matched, counts


if __name__ == "__main__":
    folder = Path(__file__).resolve().parents[1] / "docs/d-retries"
    n, counts = check(folder)
    print("历史三星原帧条件通过", n, "手")
    print("首次失守前运动方向", motion(folder))
    print("抽禁 关卡 组别 有效局 通关 三星")
    for group, row in counts.items():
        print(*group, *row)
