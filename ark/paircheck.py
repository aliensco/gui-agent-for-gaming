"""用 1-7 已存图比较提案。此模块无设备接口，不把反事实提案当成游戏结果。"""

import argparse
import hashlib
import json
from pathlib import Path

from ark.brain import Brain, BrainError
from ark.cloud import client_for
from ark.ld9 import read, save
from ark.study import SKILLS

# 仅列本次选中的四名干员在当时卡栏上的观测，费用已按原图大字与卡牌各自核对。
CASES = {
    27: (18, [], [("山", 160, 10), ("能天使", 480, 13), ("煌", 1228, 23), ("艾雅法拉", 1014, 20)]),
    32: (20, [[2, 3]], [("能天使", 407, 13), ("煌", 1228, 23), ("艾雅法拉", 990, 20)]),
}
CELLS = [([2, 3], "up"), ([3, 4], "right"), ([1, 2], "right"), ([1, 4], "right")]


def prepare(folder, fid):
    cost, occupied, cards = CASES[fid]
    image = folder / f"{fid:03d}-decision.png"
    state = dict(
        phase="battle",
        life=10,
        kills=0,
        cost=cost,
        occupied=occupied,
        calib_id="review-only-17",
        cards=[dict(name=n, cost=p, available=p <= cost, center=[x, 668]) for n, x, p in cards],
    )
    legal = {}
    for name, _, _ in cards:
        places = CELLS[:2] if name in {"山", "煌"} else CELLS[2:]
        legal[name] = [t for t, _ in places if t not in occupied]
    board = dict(
        legal=legal,
        directions=[dict(tile=t, direction=d) for t, d in CELLS],
        description="1-7，蓝门(0,3)，汇合点(2,3)，(3,3)为装置。仅有四名观测干员子集。按给定格方向选择。",
        frame_sha256=hashlib.sha256(image.read_bytes()).hexdigest(),
    )
    return image, state, board


def run(folder, out, key):
    out.mkdir(parents=True, exist_ok=False)
    for fid in CASES:
        image, state, board = prepare(folder, fid)
        save(out / f"frame-{fid}.json", dict(state=state, board=board))
        for group in "ABCD" if fid == 27 else "BCD":
            skills = (
                [(SKILLS / n / "SKILL.md").read_text(encoding="utf-8") for n in ("P1", "E1")]
                if group == "D"
                else ["", ""]
            )
            b = Brain(group, *skills, timeout=24, client=client_for(key, 24))
            try:
                _, trace = b.decide(image, fid, state, board)
            except BrainError as exc:
                trace = exc.trace
            save(out / f"{fid}-{group}.json", trace)
    return review(folder, out)


def review(folder, out):
    rows = []
    for fid in CASES:
        _, state, board = prepare(folder, fid)
        if read(out / f"frame-{fid}.json") != dict(state=state, board=board):
            raise ValueError("图片或观测不符")
        for group in "ABCD" if fid == 27 else "BCD":
            trace = read(out / f"{fid}-{group}.json")
            if (
                trace.get("image_sha256") != board["frame_sha256"]
                or trace["frame_id"] != fid
                or trace["group"] != group
            ):
                raise ValueError("图像或组别错配")
            if group == "D":
                for key, n in (("spatial", "P1"), ("resource", "E1")):
                    skill = (SKILLS / n / "SKILL.md").read_text(encoding="utf-8")
                    if hashlib.sha256(skill.encode()).hexdigest() != trace["skills"][key]:
                        raise ValueError("Skill 版本不符")
            elif trace["skills"]:
                raise ValueError("对照组不能加载规则")
            rows.append(
                dict(
                    frame=fid,
                    group=group,
                    ok=trace["ok"],
                    action=trace.get("action"),
                    reason=trace.get("error") or trace.get("reason"),
                    calls=trace["calls"],
                    cost_micro_cny=trace["cost_micro_cny"],
                )
            )
    return dict(
        rows=rows,
        calls=sum(x["calls"] for x in rows),
        cost_micro_cny=sum(x["cost_micro_cny"] for x in rows),
        dispatched=0,
        counts_toward_study=False,
        scope="固定截图横向诊断，后图独立提问。候选来自本局已知落点，不能估计泛化能力或各策略胜率。",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=Path("runs/ark-17-pilot"))
    p.add_argument("--out", type=Path, default=Path("runs/ark-pairs"))
    p.add_argument("--paid-reviewed", action="store_true")
    p.add_argument("--key-file", type=Path)
    a = p.parse_args()
    if a.paid_reviewed:
        answer = run(a.source, a.out, a.key_file)
        save(a.out / "summary.json", answer)
    else:
        answer = review(a.source, a.out)
    print(json.dumps(answer, ensure_ascii=False, indent=2))
