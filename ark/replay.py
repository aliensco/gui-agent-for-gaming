"""用标定后的视觉模块离线复查一局 PNG。不会连接设备、请求模型或计入自主通关。"""

import argparse
import csv
import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

from ark.connection import BILI, CN, decode_png
from ark.live import board_for, load_config, points
from contracts import Direction, Point, check
from vision.feedback import compare_deploy


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Deployment(_Record):
    before: PositiveInt
    drag: PositiveInt
    facing: PositiveInt
    after: PositiveInt
    operator: str = Field(min_length=1)
    tile: Point
    direction: Direction
    drag_pixel: Point | None = None
    facing_pixel: Point | None = None

    @model_validator(mode="after")
    def ordered(self):
        if not self.before < self.drag < self.facing < self.after:
            raise ValueError("部署前、拖动、选朝向和反馈帧号需严格递增")
        return self


class HUD(_Record):
    frame_id: PositiveInt
    cost: int = Field(ge=0, le=99)
    life: int = Field(ge=0, le=99)
    kills: int = Field(ge=0, le=9999)


class Labels(_Record):
    stage: str
    hud: list[HUD] = Field(default_factory=list)
    deployments: list[Deployment] = Field(default_factory=list)
    settlement: Literal["win", "loss"] | None = None


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _load(folder):
    files = [folder / n for n in ("events.jsonl", "records.jsonl") if (folder / n).is_file()]
    _check(len(files) == 1, "目录中应有且只有一份 records.jsonl 或 events.jsonl")
    path = files[0]
    _check(path.resolve().is_relative_to(folder), "索引文件越界")
    events = [json.loads(s) for s in path.read_text(encoding="utf-8-sig").splitlines() if s.strip()]
    frames = [e for e in events if e["event"] == "frame"]
    _check(frames, "没有截图事件")
    manual = path.name == "records.jsonl"
    if manual:
        pkg = frames[0].get("package")
        _check(
            pkg in (CN, BILI)
            and all(f.get("source") == "adb-readonly" and f.get("package") == pkg for f in frames),
            "只读采集来源或应用包名不一致",
        )
    else:
        run_id = frames[0].get("run_id")
        _check(run_id and all(e.get("run_id") == run_id for e in events), "混入了其他局的事件")
    return manual, events, frames


def _observe(folder, cfg, eye, gate, frames):
    rows = {}
    last = -1
    for idx, entry in enumerate(frames, 1):
        _check(
            type(entry["frame_id"]) is int
            and entry["frame_id"] == idx
            and type(entry["t_ms"]) is int
            and entry["t_ms"] >= max(0, last),
            "帧号或时间顺序错误",
        )
        last = entry["t_ms"]
        name = Path(entry["image"])
        file = (folder / name).resolve()
        _check(
            not name.is_absolute()
            and file.is_relative_to(folder)
            and file.suffix.lower() == ".png",
            "只允许局内 PNG",
        )
        data = file.read_bytes()
        sha = _digest(data)
        _check(sha == entry["sha256"], f"第 {idx} 帧文件摘要不一致")
        pixels = decode_png(data)
        _check(entry["size"] == cfg.size == list(pixels.shape[1::-1]), "采集尺寸与标定不一致")
        frame = dict(
            image=entry["image"], size=cfg.size, frame_id=idx, run_id="readonly", view="unknown"
        )
        state, detail = eye.inspect(folder, frame)
        _check(sha == _digest(file.read_bytes()), "复查中图片发生变化")
        state = check(dict(state, event="state", run_id="readonly", frame_id=idx, t_ms=last))
        view = detail["view"]
        if view == "unknown" or entry.get("role") == "practice":
            try:
                gate.verify(pixels)
                view = "practice"
            except ValueError:
                pass
        board = (
            board_for(eye, state, detail)
            if view == "battle" and state["phase"] == "battle"
            else None
        )
        reference = sha in eye.reference_hashes or _digest(pixels.tobytes()) in eye.reference_pixels
        rows[idx] = dict(
            frame_id=idx,
            t_ms=last,
            image=entry["image"],
            sha256=sha,
            role=entry.get("role"),
            reference_reused=reference,
            state=state,
            view=view,
            detail=detail,
            board=board,
        )
    return rows


def _logged(events, rows):
    """从原始操作与最后一次同号回执推导帧索引，视觉读数另行计算。"""
    logged = []
    for e in events:
        if e["event"] != "action":
            continue
        act = check(e["payload"])
        _check(act["type"] == "deploy" and act["run_id"] == e["run_id"], "非本局部署动作")
        begin = act["frame_id"]
        receipts = [
            r for r in events if r["event"] == "receipt" and r["action_id"] == act["action_id"]
        ]
        if not receipts:
            logged.append((None, dict(action_id=act["action_id"], reason="missing_receipt")))
            continue
        end = receipts[-1]["after_frame"]

        def middle(role):
            found = [i for i, r in rows.items() if begin < i < end and r["role"] == role]
            _check(len(found) == 1, f"动作 {act['action_id']} 的 {role} 证据缺失或重复")
            return found[0]

        item = Deployment(
            before=begin,
            drag=middle("holding-drag"),
            facing=middle("direction"),
            after=end,
            operator=act["operator"],
            tile=act["tile"],
            direction=act["direction"],
        )
        logged.append(
            (
                item,
                dict(
                    action_id=act["action_id"],
                    expected=receipts[-1]["result"]["status"],
                    endpoints={k: e[k] for k in ("card", "drag", "face", "end")},
                ),
            )
        )
    return logged


def _deployment(item, rows, cfg, eye, logged):
    before, drag, face, after = (
        rows[id_] for id_ in (item.before, item.drag, item.facing, item.after)
    )
    pre, post = before["state"], after["state"]
    action = check(
        dict(
            event="action",
            run_id="readonly",
            frame_id=item.before,
            type="deploy",
            action_id=f"review-{item.before}",
            t_ms=drag["t_ms"],
            operator=item.operator,
            tile=item.tile,
            direction=item.direction,
        )
    )
    board = before["board"] or {"legal": {}, "directions": []}
    card = next((c for c in pre["cards"] if c["name"] == item.operator), None)
    checks = dict(
        order=[before["view"], drag["view"], face["view"], after["view"]]
        == ["battle", "drag", "direction", "battle"],
        known_hud=all(pre[k] is not None for k in ("cost", "life", "kills")),
        affordable=bool(
            card
            and card["available"]
            and card["cost"] is not None
            and pre["cost"] is not None
            and card["cost"] <= pre["cost"]
        ),
        legal_tile=item.tile in board["legal"].get(item.operator, []),
        legal_direction=dict(tile=item.tile, direction=item.direction) in board["directions"],
    )
    expected = None
    detail = {}
    if checks["legal_tile"] and checks["legal_direction"] and card:
        drag_px, face_px, end_px = points(eye, action, cfg.drag_px)
        expected = dict(card=card["center"], drag=drag_px, face=face_px, end=end_px)
        for view, xy in (("drag", item.drag_pixel), ("direction", item.facing_pixel)):
            if xy is not None:
                detail[view] = eye.geo.measure(view, item.tile, xy)
                checks[view + "_center"] = detail[view]["passed"]
    evidence = compare_deploy(action, pre, post, after["detail"])
    checks["visual_receipt"] = evidence["status"] == "confirmed"
    if logged:
        checks["matches_logged_parameters"] = expected == logged["endpoints"]
        checks["matches_logged_receipt"] = evidence["status"] == logged["expected"]
    return dict(
        annotation=item.model_dump(),
        logged=logged,
        checks=checks,
        predicted_points=expected,
        center_errors=detail,
        visual=evidence,
        consistent=all(checks.values()),
    )


def _hud(rows, labels):
    used = set()
    totals = dict(cost=0, life=0, kills=0)
    details = []
    for label in labels:
        _check(label.frame_id in rows, "HUD 引用了不存在的帧")
        row = rows[label.frame_id]
        _check(row["sha256"] not in used, "HUD 标签含重复截图")
        _check(not row["reference_reused"], "HUD 复核不可使用标定集截图")
        used.add(row["sha256"])
        marks = {}
        for key in totals:
            marks[key] = row["view"] == "battle" and row["state"][key] == getattr(label, key)
            totals[key] += int(marks[key])
        details.append(dict(label=label.model_dump(), matches=marks))
    return dict(n=len(details), correct=totals, comparisons=details)


def replay(folder, session, out, labels=None):
    folder, session, out = Path(folder).resolve(), Path(session).resolve(), Path(out).resolve()
    _check(not out.exists(), "输出目录已存在，请选择新目录")
    cfg, eye, gate = load_config(session)
    manual, events, frames = _load(folder)
    truth = (
        Labels.model_validate_json(Path(labels).read_text(encoding="utf-8-sig"))
        if labels
        else Labels(stage=cfg.stage)
    )
    _check(truth.stage == cfg.stage, "标签关卡与标定不符")
    _check(manual or not truth.deployments, "实机动作日志不能用外部动作标注替换")
    rows = _observe(folder, cfg, eye, gate, frames)
    indexed = [(item, None) for item in truth.deployments] if manual else _logged(events, rows)
    results = []
    last = 0
    for item, original in indexed:
        if item is None:
            results.append(dict(logged=original, consistent=False))
            continue
        _check(item.before >= last and item.after <= len(rows), "动作越界、重叠或次序不正确")
        last = item.after
        results.append(_deployment(item, rows, cfg, eye, original))
    end = [i for i, r in rows.items() if r["view"] == "settlement"]
    observed = None
    if len(rows) >= 2 and end[-2:] == [len(rows) - 1, len(rows)]:
        first, second = rows[len(rows) - 1], rows[len(rows)]
        phase = first["state"]["phase"]
        if (
            first["image"] != second["image"]
            and first["t_ms"] < second["t_ms"]
            and phase == second["state"]["phase"]
            and phase in ("win", "loss")
            and any(
                r["view"] == "battle"
                and r["state"]["cost"] is not None
                and r["state"]["phase"] == "battle"
                for r in rows.values()
            )
        ):
            observed = phase
    summary = dict(
        mode="ark-offline-review",
        source="manual_or_observed" if manual else "recorded_action_log",
        autonomous_win=None,
        counts_toward_study=False,
        issued_actions=0,
        api_calls=0,
        stage=cfg.stage,
        calibration=eye.geo.calibration_id("battle"),
        frames=len(rows),
        calibration_overlaps=sum(r["reference_reused"] for r in rows.values()),
        readable_battle_frames=sum(
            r["view"] == "battle"
            and r["state"]["phase"] == "battle"
            and all(r["state"][k] is not None for k in ("cost", "life", "kills"))
            for r in rows.values()
        ),
        hud=_hud(rows, truth.hud),
        deployments=results,
        consistent_deployments=sum(r["consistent"] for r in results),
        settlement=dict(
            candidates=end,
            observed=observed,
            expected=truth.settlement,
            matches=None if truth.settlement is None else observed == truth.settlement,
        ),
        note="只读复查截图与既有记录，不能证明操作者身份、无人干预或自主通关。",
    )
    out.mkdir(parents=True, exist_ok=False)
    with (
        (out / "frames.jsonl").open("x", encoding="utf8") as file,
        (out / "hud.csv").open("x", encoding="utf-8-sig", newline="") as table,
    ):
        csvout = csv.writer(table)
        csvout.writerow(
            ("frame_id", "t_ms", "view", "phase", "cost", "life", "kills", "calibration_overlap")
        )
        for i, r in rows.items():
            file.write(json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n")
            st = r["state"]
            csvout.writerow(
                (
                    i,
                    r["t_ms"],
                    r["view"],
                    st["phase"],
                    st["cost"],
                    st["life"],
                    st["kills"],
                    r["reference_reused"],
                )
            )
    (out / "review.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path, help="单局 records.jsonl 或 events.jsonl 所在目录")
    p.add_argument("--session", type=Path, required=True)
    p.add_argument("--labels", type=Path, help="独立人工标注 JSON，可省略")
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    try:
        report = replay(a.folder, a.session, a.out, a.labels)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.error(str(exc))
    print(
        json.dumps(
            {k: v for k, v in report.items() if k not in ("hud", "deployments")},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
