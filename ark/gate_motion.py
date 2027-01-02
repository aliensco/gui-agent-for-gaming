"""从首次耐久下降前的相邻实拍帧提取进门方向的运动证据。无法区分敌人和特效。"""

import cv2
import numpy as np


def before_loss(events):
    """只取首次掉耐久前两个连续战斗视图。不能跨暂停、拖动或相隔太久。"""
    start = frame = None
    recent = []
    for r in events:
        if r["event"] == "frame":
            frame = r if r["image"].endswith("-view.png") else None
            if not frame:
                recent.clear()
        elif r["event"] == "view" and frame:
            h = r["hud"]
            if not all(type(h.get(k)) is int for k in ("life", "total", "kills")):
                recent.clear()
                frame = None
                continue
            start = start or h
            if h["total"] != start["total"] or h["kills"] > h["total"] // 4:
                return
            if h["life"] < start["life"]:
                if len(recent) == 2 and all(
                    50 <= b["t_ms"] - a["t_ms"] <= 650 for a, b in zip(recent, [recent[1], frame])
                ):
                    return recent
                return
            recent = recent[-1:] + [frame]
            frame = None


def tracks(a, b, windows):
    """相邻帧内的小图块双向匹配。高速目标可能在两次采集间移动半格。"""
    if a.shape != b.shape or a.ndim != 2 or not windows:
        return
    shift, quality = cv2.phaseCorrelate(a.astype(np.float32), b.astype(np.float32))
    if not np.isfinite(quality) or quality < 0.2 or np.linalg.norm(shift) > 2:
        return
    mask = np.zeros(a.shape, np.uint8)
    for goal, unit, length in windows:
        cv2.line(
            mask,
            tuple(goal.astype(int)),
            tuple((goal - unit * length * 2).astype(int)),
            255,
            round(length),
        )
    mask[cv2.absdiff(a, b) < 16] = 0
    points = cv2.goodFeaturesToTrack(a, 300, 0.004, 6, mask=mask)
    if points is None:
        return
    scale = np.median([w[2] for w in windows])
    radius = max(6, round(0.14 * scale))
    extent = radius + round(scale)

    def match(src, dst, x, y):
        if x < radius or y < radius or x + radius > src.shape[1] or y + radius > src.shape[0]:
            return
        tile = src[y - radius : y + radius, x - radius : x + radius]
        x0, y0 = max(x - extent, 0), max(y - extent, 0)
        region = dst[y0 : y + extent, x0 : x + extent]
        _, score, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(region, tile, cv2.TM_CCOEFF_NORMED))
        if score >= 0.73:
            return np.array([u + x0 + radius, v + y0 + radius])

    valid = []
    for p in points[:, 0].astype(int):
        target = match(a, b, *p)
        if target is None or np.linalg.norm(target - p) < 0.06 * scale:
            continue
        back = match(b, a, *target)
        if back is not None and np.linalg.norm(back - p) < 3:
            valid.append((p, target - p))
    if valid:
        return np.asarray(valid).transpose(1, 0, 2)


def entering(a, b, lanes, center):
    """每条直道只看最后两格。多个门同时有明显运动则保留未知。"""
    windows = {}
    for door, cells in lanes.items():
        if not cells:
            continue
        goal = np.asarray(center(door), float)
        v = goal - center(cells[0])
        length = np.linalg.norm(v)
        if length >= 10:
            windows[door] = (goal, v / length, length)
    data = tracks(a, b, list(windows.values()))
    if data is None:
        return
    p, motion = data
    votes = []
    for door, (goal, unit, length) in windows.items():
        side = np.array([-unit[1], unit[0]])
        offset = goal - [0, 0.12 * length] - p
        distance = np.sum(offset * unit, axis=1) / length
        forward = np.sum(motion * unit, axis=1) / length
        keep = (
            (distance > -0.15)
            & (distance < 1.9)
            & (np.abs(np.sum(offset * side, axis=1)) < 0.36 * length)
            & (forward > 0.07)
            & (forward < 0.95)
            & (np.abs(np.sum(motion * side, axis=1)) < 0.55 * forward * length)
        )
        votes.append((int(keep.sum()), door))
    if not votes:
        return
    count, door = max(votes)
    if count < 6 or any(other != door and n * 2 >= count for n, other in votes):
        return
    return dict(door=list(door), lane=[list(t) for t in lanes[door]], points=count)


def prompt(evidence):
    if not evidence:
        return ""
    return (
        f"上回首次掉耐久前，画面中有一组特征沿{evidence['lane']}向蓝门{evidence['door']}移动。"
        "这是疑似先漏的路线，可能受特效干扰。优先让首名能持续接敌的低费先锋守这一路，"
        "朝来敌一侧，让早期火力覆盖它。其他路有人不能替这一路挡，开旗时不挡。"
        "检查本局画面和可放格，若局面不同自行改判。"
    )
