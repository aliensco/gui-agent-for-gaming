"""可独立使用的三星演习回放。输入已经过执行器验收的记录，不调用模型，不接管设备。"""

import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from ark import gate_motion, opening_review, winning_line


@dataclass(frozen=True)
class Conditions:
    stage: str
    account: str
    draft: str
    calibration: str
    gear: tuple

    @classmethod
    def for_team(cls, stage, account, draft, calibration, gear):
        if not all((stage, account, draft, calibration, gear)):
            raise ValueError("缺少关卡、名单、抽禁、标定或技能信息")
        return cls(stage, account, draft, calibration, tuple(sorted(gear.items())))


@dataclass(frozen=True)
class Victory:
    key: Conditions
    time: str
    log: str
    steps: tuple

    @classmethod
    def read(cls, folder, key, receipt):
        """receipt 来自独立回执审计。再次比对原日志、来源、名单和结算，不从星级文件名推断。"""
        if (
            receipt["status"] != "有效"
            or receipt["stars"] != 3
            or receipt["decisions"] < 1
            or receipt["condition"] != key
            or not receipt["autonomous"]
            or receipt["external_reference"]
        ):
            return
        raw = (Path(folder) / "events.jsonl").read_bytes()
        if sha256(raw).hexdigest() != receipt["log"]:
            raise ValueError("已核对的日志已变化")
        events = [json.loads(s) for s in raw.splitlines()]
        if not winning_line.has_three_stars(folder, events):
            return
        steps = winning_line.line(events)
        if not steps or not all(r["operator"] in dict(key.gear) for r in steps):
            return
        return cls(key, events[0]["utc"], receipt["log"], tuple(steps))

    def advise(self, current, confirmed, context, slots):
        """只对签名一致的队伍，生成一条本帧建议。返回空值时沿用原决策。"""
        if current == self.key:
            return winning_line.suggest(self.steps, confirmed, context, slots)


def latest(records, current):
    return max((r for r in records if r and r.key == current), key=lambda r: r.time, default=None)


@dataclass(frozen=True)
class Opening:
    """可选的同队早期失守复盘。接收执行器已验收的原日志和同一地图的投影。"""

    key: Conditions
    log: str
    note: dict
    motion: dict | None

    @classmethod
    def read(cls, folder, key, receipt, *, lanes=None, center=None):
        if (
            receipt["condition"] != key
            or receipt["status"] != "有效"
            or receipt["stars"] not in (0, 2)
            or receipt["decisions"] < 1
            or not receipt["autonomous"]
            or receipt["external_reference"]
        ):
            return
        folder = Path(folder)
        raw = (folder / "events.jsonl").read_bytes()
        if sha256(raw).hexdigest() != receipt["log"]:
            raise ValueError("开局来源有变化")
        rows = [json.loads(s) for s in raw.splitlines()]
        if (
            not rows
            or rows[-1]["event"] != "usage"
            or any(r["event"] in ("abort", "timeout", "input_stop", "guard_stop") for r in rows)
        ):
            return
        note = opening_review.evidence(rows)
        if not note or not all(a[0] in dict(key.gear) for a in note["开局实落"]):
            return
        motion = None
        pair = gate_motion.before_loss(rows)
        if lanes and center and pair and note["首次掉耐久"]:
            import cv2
            import numpy as np

            images = []
            for rec in pair:
                f = folder / rec["image"]
                if f.name != rec["image"] or f.is_symlink():
                    raise ValueError("门前帧路径有误")
                data = f.read_bytes()
                if sha256(data).hexdigest() != rec["sha256"]:
                    raise ValueError("门前帧与日志不符")
                im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
                if im is None:
                    raise ValueError("无法读取门前帧")
                images.append(im)
            motion = gate_motion.entering(*images, lanes, center)
        return cls(key, receipt["log"], note, motion)

    def prompt(self):
        return opening_review.prompt(self.note) + gate_motion.prompt(self.motion)


def replay_sample(folder):
    """只校验已公开的结算裁剪和动作片段，不重新给历史整局打分。"""
    sample = json.loads((Path(folder) / "replay.json").read_bytes())
    if not winning_line.has_result_pair(folder, sample["frames"]):
        raise ValueError("结算帧不匹配")
    pairs = sample["events"]
    plan = winning_line.line([e["receipt"] for e in pairs])
    confirmed = []
    for pair in pairs:
        hint = winning_line.suggest(plan, confirmed, pair["context"], pair["slots"])
        move = pair["receipt"]["action"]
        if not hint or hint["need"] or winning_line.signature(hint) != winning_line.signature(move):
            raise ValueError(f"第{len(confirmed) + 1}手无法复核")
        confirmed.append(move)
    return len(confirmed)


if __name__ == "__main__":
    count = replay_sample(Path(__file__).resolve().parents[1] / "docs/d-retries/sample")
    print(f"结算双帧均为三星。已确认部署中有 {count} 手通过原帧条件回放。")
