"""《明日方舟》单次演习调度。执行器只接收当前标定所得的坐标。"""

import hashlib
import json
import math
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ark.brain import MODEL, Brain, BrainError
from ark.cloud import client_for
from ark.connection import connect
from ark.device import DeviceError
from ark.study import ticket
from contracts import check
from vision.feedback import compare_deploy
from vision.images import crop, read_image, similarity
from vision.perception import BattleVision


class Practice(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    image: str
    button: list[int]
    mode: list[int]
    stage: list[int]


class Config(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    stage: str = Field(min_length=1)
    profile: str
    practice: Practice
    size: list[int] = Field(min_length=2, max_length=2)
    drag_px: int = Field(ge=30, le=600)
    max_life: int | None = Field(default=None, gt=0)
    total_enemies: int | None = Field(default=None, gt=0)
    adb: str | None = None
    serial: str | None = None
    hwnd: int | None = None
    package: str | None = None
    max_calls: int = Field(default=20, ge=2, le=100)
    max_seconds: int = Field(default=480, ge=30, le=1800)
    max_age_ms: int = Field(default=9000, ge=500, le=20000)
    max_recovery: int = Field(default=0, ge=0, le=10)
    model_timeout: int = Field(default=12, ge=1, le=30)
    masks: list[list[int]] = Field(default_factory=list)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, obj):
    with path.open("x", encoding="utf-8") as file:
        json.dump(obj, file, ensure_ascii=False, indent=2, allow_nan=False)


class StartCheck:
    """已选演习的确认页。全图和三个不相交局部均须通过。"""

    def __init__(self, base, cfg):
        self.ref = read_image(base, cfg.practice.image)
        if list(self.ref.shape[1::-1]) != cfg.size:
            raise ValueError("演习确认页尺寸不一致")
        marker = np.zeros(self.ref.shape[:2], np.uint8)
        self.refs = []
        for field in ("mode", "stage", "button"):
            rect = getattr(cfg.practice, field)
            area = crop(self.ref, rect)
            mask = crop(marker, rect)
            if mask.any() or min(area.shape[:2]) < 8 or max(cv2.meanStdDev(area)[1].ravel()) < 12:
                raise ValueError("演习标志、关卡标志、确认按钮应清晰且互不重叠")
            mask[:] = 1
            self.refs.append((rect, area))
        x, y, w, h = cfg.practice.button
        self.point = (x + w // 2, y + h // 2)

    def verify(self, img):
        if img.shape != self.ref.shape or similarity(img, self.ref) < 0.91:
            raise ValueError("不在登记的演习确认页")
        if any(similarity(crop(img, r), patch) < 0.966 for r, patch in self.refs):
            raise ValueError("演习模式、关卡或开始按钮不匹配")
        return self.point


def load_config(path):
    path = Path(path).resolve()
    cfg = Config.model_validate_json(path.read_bytes().decode("utf-8-sig"))
    profile = (path.parent / cfg.profile).resolve()
    if not profile.is_relative_to(path.parent):
        raise ValueError("标定须位于会话目录")
    eye = BattleVision(profile)
    if eye.source != "capture" or list(eye.size) != cfg.size:
        raise ValueError("实机必须使用同分辨率真实标定，不接受合成配置")
    if not any(direction for _, direction, _ in eye.positive):
        raise ValueError("缺少有方向标注的部署后样本，无法确认动作")
    gate = StartCheck(path.parent, cfg)
    for rect in cfg.masks:
        crop(gate.ref, rect)
    if cfg.drag_px > min(cfg.size) * 0.45:
        raise ValueError("朝向拖动长度超出视口限制")
    return cfg, eye, gate


def board_for(eye, state, detail):
    directions = [dict(tile=tile, direction=facing) for tile, facing, _ in eye.positive if facing]
    verified = {tuple(d["tile"]) for d in directions}
    return dict(
        legal={
            name: [t for t in tiles if tuple(t) in verified]
            for name, tiles in detail["legal"].items()
        },
        directions=directions,
        description=eye.config.get("description", "按截图观察道路和敌人，仅使用已校准的空格。"),
        ranges={k: op.get("range", []) for k, op in eye.config["operators"].items()},
        centers=[dict(tile=t, pixel=eye.grid_center(state["calib_id"], t)) for t in eye.tiles],
    )


def unchanged(before, now, action, recovery=0):
    if before["phase"] != "battle" or now["phase"] != "battle":
        return False
    if any(before[k] != now[k] for k in ("calib_id", "life", "kills", "occupied", "cards")):
        return False
    if action["type"] != "deploy" or action["frame_id"] != before["frame_id"]:
        return False
    if now["frame_id"] <= before["frame_id"] or None in (now["cost"], before["cost"]):
        return False
    if not 0 <= now["cost"] - before["cost"] <= recovery:
        return False
    target = action["operator"]
    card = next((c for c in now["cards"] if c["name"] == target), None)
    return bool(
        card
        and card["available"]
        and card in before["cards"]
        and card["cost"] is not None
        and card["cost"] <= now["cost"]
    )


def points(eye, action, px):
    tile = action["tile"]
    geo = eye.geo
    drag, face = [geo.grid_center(geo.calibration_id(v), tile) for v in ("drag", "direction")]
    ux, uy = dict(left=(-1, 0), right=(1, 0), up=(0, -1), down=(0, 1))[action["direction"]]
    end = [face[0] + px * ux, face[1] + px * uy]
    if not all(0 <= p < dim for p, dim in zip(end, eye.size, strict=True)):
        raise ValueError("指定方向拖动超出内容区")
    return drag, face, end


class Mission:
    def __init__(self, folder, cfg, eye, gate, device, brain, spec):
        self.root, self.cfg, self.eye, self.gate = Path(folder), cfg, eye, gate
        self.device, self.brain = device, brain
        self.fid = 0
        self.root.joinpath("frames").mkdir(exist_ok=False)
        self.run_id = spec["slot"]
        self.row = dict(
            **{k: v for k, v in spec.items() if not k.endswith("_text")},
            run_id=self.run_id,
            mode="ark-live" if eye.source == "capture" else "test-only",
            started=False,
            manual=False,
            life=None,
            kills=None,
            max_life=cfg.max_life,
            total_enemies=cfg.total_enemies,
            outcome="interrupted",
            invalid=0,
            first_deploy_ok=False,
            calls=0,
            cost_micro_cny=0,
            duration_ms=0,
            failures=[],
            actions=0,
            confirmed=0,
            video="run.avi",
            events="events.jsonl",
            settlement=None,
            started_utc=datetime.now(UTC).isoformat(),
        )

    def ms(self):
        return round((time.monotonic() - self.device.started) * 1000)

    def log(self, kind, **data):
        item = dict(event=kind, t_ms=self.ms(), run_id=self.run_id, **data)
        with (self.root / "events.jsonl").open("a", encoding="utf8") as f:
            f.write(json.dumps(item, ensure_ascii=False, allow_nan=False) + "\n")
        return item

    def snapshot(self, role, data=None):
        self.device.check_stop()
        if self.ms() > self.cfg.max_seconds * 1000:
            raise TimeoutError("超过单局时限")
        t0 = self.ms()
        if data is None:
            data = self.device.capture()
        self.fid += 1
        name = f"frames/{self.fid:05}-{role}.png"
        with (self.root / name).open("xb") as file:
            file.write(data)
        return self.log(
            "frame",
            image=name,
            frame_id=self.fid,
            size=self.cfg.size,
            role=role,
            view="unknown",
            sha256=sha(data),
            capture_ms=self.ms() - t0,
        )

    def observe(self, role, data=None):
        frame = self.snapshot(role, data)
        state, detail = self.eye.inspect(self.root, frame)
        state = check(
            dict(event="state", run_id=self.run_id, frame_id=self.fid, t_ms=self.ms(), **state)
        )
        self.log(
            "perception",
            state=state,
            view=detail["view"],
            reasons=detail["reasons"],
            scores=detail["scores"],
            vision_ms=self.ms() - frame["t_ms"],
        )
        return frame, state, detail

    def model_image(self, frame):
        if not self.cfg.masks:
            return self.root / frame["image"], frame["sha256"]
        img = read_image(self.root, frame["image"])
        for rect in self.cfg.masks:
            crop(img, rect)[:] = 0
        path = self.root / f"frames/{frame['frame_id']:05}-masked.png"
        data = cv2.imencode(".png", img)[1].tobytes()
        with path.open("xb") as f:
            f.write(data)
        return path, sha(data)

    def settle(self, frame, state):
        if state["phase"] not in ("win", "loss"):
            return False
        if not self.row["started"] or "last_visible" not in self.row:
            raise ValueError("未确认本局战斗读数，不能认定结算")
        # 结算界面的短暂误匹配不能终结对局并记为胜负。
        time.sleep(0.15)
        final, result, detail = self.observe("settlement")
        if detail["view"] != "settlement" or result["phase"] != state["phase"]:
            raise ValueError("结算画面复核不一致，停止输入")
        # 结算画面没有可靠的末次击杀或耐久读数时保留未知。
        self.row.update(
            settlement=final["image"],
            life=result["life"],
            kills=result["kills"],
        )
        if result["phase"] == "win" and not self.row["confirmed"]:
            # 保留实际结算图，但不能把未证实任何动作的胜局算作智能体通关。
            self.row["failures"].append("no_confirmed_deployment")
        else:
            self.row["outcome"] = result["phase"]
        self.log(
            "settlement",
            first_image=frame["image"],
            image=final["image"],
            observed=result["phase"],
            outcome=self.row["outcome"],
        )
        return True

    def gesture(self, action, state, detail):
        name, tile = action["operator"], action["tile"]
        if tile not in detail["legal"].get(name, []):
            raise ValueError("目标格上无法部署指定干员")
        if not any(t == tile and d == action["direction"] for t, d, _ in self.eye.positive):
            raise ValueError("目标格缺少指定朝向的部署证据")
        card = next(c for c in state["cards"] if c["name"] == name)
        drag, face, end = points(self.eye, action, self.cfg.drag_px)
        event = check(
            dict(
                action,
                frame_id=state["frame_id"],
                t_ms=self.ms(),
                event="action",
                action_id=f"deploy-{self.fid}",
                run_id=self.run_id,
            )
        )

        def require(view):
            def check_view(data):
                _, reading, info = self.observe("holding-" + view, data)
                return reading["phase"] == "battle" and info["view"] == view

            return check_view

        self.device.drag(tuple(card["center"]), tuple(drag), require("drag"))
        _, choice, info = self.observe("direction")
        if choice["phase"] != "battle" or info["view"] != "direction":
            raise ValueError("未见选朝向界面，禁止第二次拖动")
        self.device.drag(tuple(face), tuple(end), require("direction"))
        # 中途被设备拦截的拖动只保留底层手势记录，不计为已派发的完整部署。
        self.row["actions"] += 1
        self.log("action", payload=event, card=card["center"], drag=drag, face=face, end=end)
        verify_start = self.ms()
        for attempt in range(3):
            frame, after, data = self.observe("feedback")
            receipt = compare_deploy(event, state, after, data)
            self.log(
                "receipt",
                action_id=event["action_id"],
                after_frame=self.fid,
                result=receipt,
                verify_ms=self.ms() - verify_start,
            )
            if receipt["status"] == "confirmed":
                self.brain.confirm(action)
                self.row["confirmed"] += 1
                if self.row["actions"] == 1:
                    self.row["first_deploy_ok"] = True
                return False
            if self.settle(frame, after):
                self.row["failures"].append("last_action_unverified")
                return True
            if attempt < 2:
                time.sleep(0.15)
        self.row["invalid"] += 1
        raise ValueError("无法确认落点、头像及方向，停手且不重复部署")

    def execute(self):
        self.device.record()
        for _ in range(2):
            frame = self.snapshot("practice")
            point = self.gate.verify(read_image(self.root, frame["image"]))
        self.device.tap(point)
        self.row["started"] = True
        self.log("start", point=point, frame_id=self.fid)
        self.device.loading(20)
        in_battle = False
        seen_at = self.ms()
        misses = 0
        last_decision = -3000
        last_key = None
        observe_only = False
        while True:
            frame, state, detail = self.observe("observe")
            if self.settle(frame, state):
                return
            if state["phase"] != "battle" or detail["view"] != "battle":
                misses += 1
                if (in_battle and misses >= 4) or (not in_battle and self.ms() - seen_at > 90_000):
                    raise ValueError("无法确认战斗界面，终止本次运行")
                time.sleep(0.2)
                continue
            in_battle, misses = True, 0
            if state["cost"] is None or state["life"] in (0, None) or state["kills"] is None:
                self.log("wait", reason="unknown_hud")
                time.sleep(0.2)
                continue
            self.row["last_visible"] = {k: state[k] for k in ("cost", "life", "kills")}
            if observe_only:
                time.sleep(0.2)
                continue
            key = (
                state["life"],
                state["kills"],
                tuple(c["name"] for c in state["cards"] if c["available"]),
            )
            if last_key == key and self.ms() - last_decision < 2500:
                time.sleep(0.2)
                continue
            last_key, last_decision = key, self.ms()
            board = board_for(self.eye, state, detail)
            png, board["frame_sha256"] = self.model_image(frame)
            try:
                action, trace = self.brain.decide(png, self.fid, state, board)
            except BrainError as exc:
                # 单局调用配额用尽后只观察已部署干员的战果。异常中断仍然上抛。
                if exc.code != "call_limit" or not self.row["confirmed"]:
                    raise
                observe_only = True
                self.log("observe_only", reason=exc.code, frame_id=self.fid, calls=self.brain.calls)
                continue
            self.log(
                "proposal",
                frame_id=self.fid,
                input_image=png.relative_to(self.root).as_posix(),
                decision_ms=self.ms() - last_decision,
                board=board,
                trace=trace,
                action=action,
            )
            if action["type"] == "wait":
                time.sleep(0.15)
                continue
            if action["type"] != "deploy":
                raise InterruptedError("模型停止")
            newer, fresh, current = self.observe("recheck")
            if self.settle(newer, fresh):
                return
            age = self.ms() - frame["t_ms"] + frame["capture_ms"]
            elapsed = newer["t_ms"] - frame["t_ms"]
            allowance = min(self.cfg.max_recovery, math.ceil(elapsed / 1000))
            if (
                age > self.cfg.max_age_ms
                or current["view"] != "battle"
                or not unchanged(state, fresh, action, allowance)
                or action["tile"] not in current["legal"].get(action["operator"], [])
            ):
                self.log("rejected", reason="stale_or_changed", frame_id=action["frame_id"])
                self.row["invalid"] += 1
                self.brain.discard(action)
                continue
            self.log(
                "authorized",
                proposal=action["frame_id"],
                fresh_frame=newer["frame_id"],
                age_ms=age,
                cost_before=state["cost"],
                cost_fresh=fresh["cost"],
                permitted_recovery=allowance,
            )
            if self.gesture(action, fresh, current):
                return

    def run(self):
        try:
            self.execute()
        except (Exception, KeyboardInterrupt) as exc:
            if isinstance(exc, BrainError):
                reason = "timeout" if exc.code == "timeout" else "model"
                self.log("brain_error", trace=exc.trace)
            elif isinstance(exc, (InterruptedError, KeyboardInterrupt)):
                self.row["manual"] = True
                reason = "manual_stop"
            elif isinstance(exc, TimeoutError):
                reason = "timeout"
            elif isinstance(exc, DeviceError):
                reason = "execution"
            else:
                reason = "vision" if isinstance(exc, ValueError) else "internal"
            self.row["failures"].append(reason)
            self.log(
                "stop",
                reason=reason,
                error=type(exc).__name__,
                message=str(exc) if isinstance(exc, (BrainError, DeviceError, ValueError)) else "",
            )
        finally:
            self.row.update(
                duration_ms=self.ms(),
                calls=self.brain.calls,
                cost_micro_cny=self.brain.cost_micro_cny,
            )
        return self.row


def run(study, slot, config, one_practice=False, key_file=None):
    if not one_practice:
        raise ValueError("需要 --one-practice 确认当前是允许自动化的单局演习")
    spec = ticket(study, slot)
    cfg, eye, gate = load_config(config)
    if cfg.stage != spec["stage"] or MODEL != spec["model"]:
        raise ValueError("当前关卡或模型与本局登记不一致")
    folder = Path(study) / "runs" / slot
    if folder.exists():
        raise FileExistsError("局号已使用，禁止覆盖")
    from ark.study import check_settings

    settings = dict(
        model=MODEL,
        max_calls=cfg.max_calls,
        max_age_ms=cfg.max_age_ms,
        calibration=eye.geo.calibration_id("battle"),
        max_seconds=cfg.max_seconds,
        profile_sha256=sha(json.dumps(eye.config, sort_keys=True).encode()),
        reference_sha256=sorted(eye.reference_hashes),
        session_sha256=sha(Path(config).read_bytes()),
        model_timeout=cfg.model_timeout,
        drag_px=cfg.drag_px,
        max_recovery=cfg.max_recovery,
    )
    check_settings(study, slot, settings)
    brain = Brain(
        spec["group"],
        spec["p_text"],
        spec["e_text"],
        cfg.max_calls,
        cfg.model_timeout,
        client=client_for(key_file, cfg.model_timeout),
    )
    brain.preflight()
    with TemporaryDirectory() as tmp, connect(cfg.model_dump(), Path(tmp)) as dev:
        gate.verify(cv2.imdecode(np.frombuffer(dev.capture(), np.uint8), cv2.IMREAD_COLOR))
    device = connect(cfg.model_dump(), folder)
    row = None
    try:
        with device:
            mission = Mission(folder, cfg, eye, gate, device, brain, spec)
            write(folder / "ticket.json", spec)
            write(folder / "settings.json", settings)
            row = mission.run()
    except (Exception, KeyboardInterrupt) as exc:
        if row is None:
            raise
        row.update(outcome="interrupted")
        row["failures"].append("execution")
        mission.log("stop", reason="video_close", error=type(exc).__name__)
    write(folder / "result.json", row)
    return row
