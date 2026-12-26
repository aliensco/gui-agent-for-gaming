"""Live C ports. The capture and input backends are injected, so CI never touches a desktop."""

from math import dist
from pathlib import Path
from shutil import copyfile
from threading import Lock
from time import monotonic, sleep

from contracts import check


class LiveCamera:
    def __init__(self, recorder, *, clock=monotonic):
        self.rec = recorder
        self.clock = clock
        self.latest = None
        self.started = None

    def capture(self, folder, frame_id):
        if Path(folder) != self.rec.folder.parent:
            raise ValueError("run folder mismatch")
        timestamp = self.clock()
        row = self.rec.frame()
        name = f"frame-{frame_id:04d}.jpg"
        target = Path(folder) / name
        if target.exists():
            raise FileExistsError(target)
        copyfile(self.rec.folder / row["image"], target)
        self.rec.log("frame_binding", camera_frame=frame_id, video_frame=row["frame_id"])
        self.started = timestamp
        self.latest = (target.parent.name, frame_id)
        return dict(image=name, size=list(row["size"]), view="unknown")


class LiveController:
    """Bind one decision to one observation. inspect and confirm are local vision callbacks."""

    def __init__(self, camera, mouse, *, calib_id, inspect, confirm, max_age_ms, armed=False):
        if not calib_id or not max_age_ms > 0:
            raise ValueError("calibration and positive time budget required")
        self.camera, self.mouse, self.rec = camera, mouse, camera.rec
        self.calib_id, self.inspect, self.confirm = calib_id, inspect, confirm
        self.budget = max_age_ms / 1000
        self.armed = armed is True
        self.seen = set()
        self.pending = None
        self.halted = False
        self.lock = Lock()

    def _fresh(self, action, phase):
        started = self.camera.clock()
        row = self.rec.frame(phase)
        self.rec.log(
            "check", action_id=action["action_id"], phase=phase, video_frame=row["frame_id"]
        )
        obs = self.inspect(self.rec.folder / row["image"], action, phase)
        if obs.get("safe") is not True or obs.get("phase") != phase:
            self.halted = True
            raise ValueError("unsafe_screen")
        if obs.get("calib_id") != self.calib_id:
            raise ValueError("calibration")
        if self.camera.clock() - started >= self.budget:
            raise ValueError("slow_check")
        return obs

    def execute(self, action, state, vision):
        with self.lock:
            return self._execute(action, state, vision)

    def _execute(self, action, state, vision):
        action, state = check(action), check(state)
        if action["event"] != "action" or state["event"] != "state":
            return "invalid_event"
        key = action["run_id"], action["action_id"]
        if key in self.seen:
            return "duplicate"
        self.seen.add(key)
        if action["type"] == "stop":
            self.halted = True
            return "wait"
        if self.halted or self.rec.stop.is_set():
            return "stopped"
        if self.pending is not None:
            return "pending_verification"
        ref = action["run_id"], action["frame_id"]
        if ref != self.camera.latest or ref != (state["run_id"], state["frame_id"]):
            return "stale"
        if state["phase"] != "battle":
            self.halted = True
            return "not_battle"
        if action["type"] == "wait":
            return "wait"
        if not self.armed:
            return "disarmed"
        if self.camera.clock() - self.camera.started >= self.budget:
            return "stale"
        if state["calib_id"] != self.calib_id:
            return "calibration"
        kind = action["type"]
        tile = action["tile"]
        attempted = False
        try:
            now = self._fresh(action, "battle")
            if kind == "deploy":
                for view in (state, now):
                    if tile in view["occupied"]:
                        return "occupied"
                    cards = [c for c in view["cards"] if c["name"] == action["operator"]]
                    if len(cards) != 1 or cards[0]["available"] is not True:
                        return "unavailable"
                    card = cards[0]
                    if view["cost"] is None or card["cost"] is None or view["cost"] < card["cost"]:
                        return "cost"
                start = card["center"]
                target = vision.grid_center(self.calib_id, tile)
                height = self.rec.window.scale[1]
                duration = max(0.30, 0.40 * dist(start, target) * 720 / height / 1000)
                if self.camera.clock() - self.camera.started >= self.budget:
                    return "stale"
                attempted = True
                self.mouse.gesture(start, target, duration=duration)
                sleep(0.20)
                panel = self._fresh(action, "direction")
                if panel["tile"] != tile:
                    raise ValueError("wrong_tile")
                self.mouse.gesture(
                    panel["origin"], panel["ends"][action["direction"]], duration=0.15
                )
            else:
                if tile not in now["occupied"] or tile not in state["occupied"]:
                    return "empty_tile"
                point = vision.grid_center(self.calib_id, tile)
                if self.camera.clock() - self.camera.started >= self.budget:
                    return "stale"
                attempted = True
                self.mouse.gesture(point)
                sleep(0.15)
                panel = self._fresh(action, "selected")
                if panel["tile"] != tile or panel[kind + "_enabled"] is not True:
                    raise ValueError("wrong_selection")
                self.mouse.gesture(panel[kind])
            self.pending = action.copy()
            self.rec.log("sent", action_id=action["action_id"], camera_frame=action["frame_id"])
            sleep(0.25)
            return "sent"
        except Exception as exc:
            self.halted = True
            self.rec.log(
                "abort", action_id=action["action_id"], error=type(exc).__name__, partial=attempted
            )
            return "partial" if attempted else "check_failed"

    def verify(self, action, after, sent):
        with self.lock:
            if sent == "wait":
                return "ok", "wait"
            if sent == "partial":
                self.halted = True
                return "unknown", "partial_input"
            if sent != "sent":
                return "rejected", sent
            pending, self.pending = self.pending, None
            self.halted = True
            if pending != action:
                return "unknown", "unmatched_action"
            try:
                after = check(after)
                if (
                    after["event"] != "state"
                    or after["run_id"] != action["run_id"]
                    or after["frame_id"] <= action["frame_id"]
                    or (after["run_id"], after["frame_id"]) != self.camera.latest
                    or after["calib_id"] != self.calib_id
                    or after["phase"] != "battle"
                ):
                    return "unknown", "missing_fresh_frame"
                occupied = action["tile"] in after["occupied"]
                if occupied != (action["type"] != "retreat"):
                    return "unknown", "unexpected_occupancy"
                if self.confirm(action, after) is not True:
                    return "unknown", "unconfirmed"
            except Exception:
                return "unknown", "verification_failed"
            self.halted = False
            return "ok", "vision_confirmed"
