"""向 C 提供部署前后的视觉证据。不能据此重试操作或自行发送回执。"""

from contracts import check


def compare_deploy(action, before, after, detail):
    """输入完整 v1 事件及 after 对应的诊断。方向证据不足时结果始终为未知。"""
    action, before, after = map(check, (action, before, after))
    if (
        action["event"] != "action"
        or action["type"] != "deploy"
        or before["event"] != "state"
        or after["event"] != "state"
    ):
        raise ValueError("需要一个部署动作和两个完整状态事件")
    valid = (
        action["run_id"] == before["run_id"] == after["run_id"] == detail.get("run_id")
        and action["frame_id"] == before["frame_id"] < after["frame_id"] == detail.get("frame_id")
        and before["t_ms"] <= action["t_ms"] <= after["t_ms"]
        and before["calib_id"] is not None
        and before["calib_id"] == after["calib_id"]
        and before["phase"] == after["phase"] == "battle"
        and detail["view"] == "battle"
    )
    if not valid:
        return dict(status="unknown", reason="inconsistent_observation")
    name, tile = action["operator"], action["tile"]
    known = any(c["name"] == name and c["available"] for c in before["cards"])
    score = detail["scores"]["avatars"].get(name)
    missing = (
        score is not None
        and score < detail["avatar_threshold"]
        and all(c["name"] != name for c in after["cards"])
    )
    landed = tile not in before["occupied"] and tile in after["occupied"]
    seen = next(
        (
            t["direction"]
            for t in detail["tiles"]
            if t["tile"] == tile and t["status"] == "occupied"
        ),
        None,
    )
    # 有自然回费，不要求差额恰等于干员标价。
    delta = None if None in (before["cost"], after["cost"]) else after["cost"] - before["cost"]
    confirmed = known and missing and landed and seen == action["direction"]
    return dict(
        status="confirmed" if confirmed else "unknown",
        operator_visible_before=known,
        card_disappeared=missing,
        new_occupancy=landed,
        observed_direction=seen,
        requested_direction=action["direction"],
        cost_delta=delta,
    )
