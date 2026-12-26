"""C 的模拟驱动。不注入鼠标事件。真实驱动还需重查窗口、焦点、标定和最新帧。"""

from contracts import check


class DemoController:
    def __init__(self, camera):
        self.camera = camera
        self.seen = set()

    def execute(self, action, state, vision):
        check(action)
        check(state)
        key = action["run_id"], action["action_id"]
        if key in self.seen:
            return "duplicate"
        self.seen.add(key)
        if (action["run_id"], action["frame_id"]) != (state["run_id"], state["frame_id"]):
            return "stale"
        if state["phase"] != "battle":
            return "not_battle"
        if action["type"] == "wait":
            return "wait"
        if action["type"] != "deploy":
            return "unsupported"
        card = next((c for c in state["cards"] if c["name"] == action["operator"]), None)
        if not card or not card["available"]:
            return "unavailable"
        if state["cost"] is None or card["cost"] is None or state["cost"] < card["cost"]:
            return "cost"
        if action["tile"] in state["occupied"]:
            return "occupied"
        try:
            point = vision.grid_center(state["calib_id"], action["tile"])
        except ValueError:
            return "calibration"
        self.camera.marks.append(point)
        self.camera.deployed.add(action["operator"])
        return "sent"

    def verify(self, action, after, sent):
        if sent == "wait":
            return "ok", "wait"
        if sent != "sent":
            return "rejected", sent
        if after["run_id"] != action["run_id"] or after["frame_id"] <= action["frame_id"]:
            return "unknown", "missing_fresh_frame"
        if action["tile"] in after["occupied"]:
            return "ok", "demo_marker_visible"
        return "unknown", "unconfirmed"
