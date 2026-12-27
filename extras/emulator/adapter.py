"""只接受本机已授权模拟器，原屏在内存完成裁剪和遮挡。无发送触控的接口。"""

import hashlib
import json
import re
import subprocess
import time
from datetime import UTC, datetime

import cv2
import numpy as np

from contracts import check
from vision.feedback import compare_deploy
from vision.images import crop, save_image
from vision.perception import BattleVision


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, obj):
    with path.open("x", encoding="utf8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


class Emulator:
    """仅通过固定 adb 命令读取。不会执行 adb connect、配对、解锁或启动应用。"""

    def __init__(self, serial, package):
        m = re.fullmatch(r"(?:127\.0\.0\.1:|emulator-)([0-9]{1,5})", serial)
        if not m or not 1 <= int(m[1]) <= 65535:
            raise ValueError("只支持已连接的本地模拟器")
        if not re.fullmatch(r"[a-zA-Z]\w*(?:\.[a-zA-Z]\w*)+", package, re.ASCII):
            raise ValueError("请指定完整测试应用包名")
        self.package = package
        self.serial = serial

    def _read(self, *args):
        return subprocess.run(
            ["adb", "-H", "127.0.0.1", "-P", "5037", "-s", self.serial, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=True,
        ).stdout

    def metadata(self):
        def read(*parts):
            return self._read("shell", *parts).decode("utf8", "replace").strip()

        model = read("getprop", "ro.product.model")
        density = read("wm", "density")
        if not model or not re.search(r"density:\s*[0-9]+", density, re.I):
            raise RuntimeError("未能确认型号或 DPI")
        return dict(model=model, density=density, package=self.package)

    def _focus(self):
        report = self._read("shell", "dumpsys", "window").decode("utf8", "replace")
        found = [line.strip() for line in report.splitlines() if "mCurrentFocus=" in line]
        if len(found) != 1 or not re.search(
            r"\s" + re.escape(self.package) + r"/[^\s}]+", found[0]
        ):
            raise RuntimeError("未能确认唯一的目标前台窗口")
        return found[0]

    def read(self):
        before = self._focus()
        png = self._read("exec-out", "screencap", "-p")
        if before != self._focus():
            raise RuntimeError("采集期间窗口变化")
        return png


def sanitized(png, size, region, masks):
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("模拟器未返回 PNG")
    image = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if image is None or list(image.shape[1::-1]) != list(size):
        raise ValueError("模拟器画面尺寸发生变化或图像损坏")
    area = crop(image, region).copy()
    for box in masks:
        crop(area, box)[:] = 0
    return area


def record(device, profile, folder, size, region, masks, count=1, interval_ms=200):
    if not 1 <= count <= 300 or not 0 <= interval_ms <= 5000 or size[0] <= size[1]:
        raise ValueError("需要横屏截图，采集 1–300 帧，间隔 0–5000 毫秒")
    for (x, y, w, h), (width, height) in [(region, size), *((box, region[2:]) for box in masks)]:
        if min(x, y) < 0 or min(w, h) < 1 or x + w > width or y + h > height:
            raise ValueError("裁剪框或遮挡框越界")
    vision = BattleVision(profile)
    if vision.source != "capture" and isinstance(device, Emulator):
        raise ValueError("采集前请提供实机标定")
    if list(vision.size) != list(region[2:]):
        raise ValueError("裁剪尺寸与标定不符")
    folder.mkdir(exist_ok=False, parents=True)
    metadata = device.metadata()
    write(
        folder / "session.json",
        dict(
            **metadata,
            run_id=folder.name,
            utc=datetime.now(UTC).isoformat(),
            source=vision.source,
            profile_sha256=sha(profile),
            references_sha256=sorted(vision.reference_hashes),
            size=size,
            region=region,
            masks=masks,
            requested=count,
            interval_ms=interval_ms,
            mode="read_only",
        ),
    )
    start = time.monotonic_ns()
    with (folder / "frames.jsonl").open("x", encoding="utf8") as f:
        for i in range(1, count + 1):
            if (folder / "STOP").exists():
                return "stopped"
            if device.metadata() != metadata:
                raise RuntimeError("设备型号或密度变化")
            if (folder / "STOP").exists():
                return "stopped"
            t0 = time.monotonic_ns()
            image = sanitized(device.read(), size, region, masks)
            now = time.monotonic_ns()
            if (folder / "STOP").exists():
                return "stopped"
            # B.inspect 依赖原图文件。先用同一组锚点在内存筛掉异常画面，再写入脱敏帧。
            detail = dict(scores={}, reasons=[])
            phase = vision._phase(image, "unknown", detail)
            if phase == "unknown":
                raise RuntimeError("画面或镜头未通过校准，已丢弃该帧")
            frame = check(
                dict(
                    run_id=folder.name,
                    event="frame",
                    frame_id=i,
                    t_ms=(now - start) // 1_000_000,
                    view=detail["view"],
                    image=f"frames/{i:04d}.png",
                    size=list(vision.size),
                )
            )
            path = folder / frame["image"]
            save_image(path, image)
            entry = dict(frame=frame, sha256=sha(path), capture_ms=(now - t0) // 1_000_000)
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            f.flush()
            if phase in ("win", "loss"):
                return "settlement"
            if i < count:
                time.sleep(interval_ms / 1000)
    return "complete"


def review(profile, folder, ids, operator, tile, direction, distance):
    """离线检查已由人完成的单次操作。不给设备发送输入。"""
    session = json.loads((folder / "session.json").read_text(encoding="utf8"))
    vision = BattleVision(profile)
    if (
        session["profile_sha256"] != sha(profile)
        or session["source"] != vision.source
        or session["references_sha256"] != sorted(vision.reference_hashes)
    ):
        raise ValueError("标定不一致")
    if len(ids) != 4 or ids != sorted(set(ids)) or ids[0] < 1:
        raise ValueError("请输入严格递增的四个帧号")
    rows = (folder / "frames.jsonl").read_text(encoding="utf8").splitlines()
    if ids[-1] > len(rows) or not 1 <= distance <= min(vision.size):
        raise ValueError("帧号或朝向距离错误")
    observations = []
    centers = {}
    for fid, view in zip(ids, ("battle", "drag", "direction", "battle"), strict=True):
        row = json.loads(rows[fid - 1])
        frame = check(row["frame"])
        if (
            frame["run_id"] != session["run_id"]
            or frame["view"] != view
            or frame["frame_id"] != fid
            or frame["image"] != f"frames/{fid:04d}.png"
            or sha(folder / frame["image"]) != row["sha256"]
        ):
            raise ValueError("局号、帧号、视角或图像摘要不符")
        fields, detail, board = vision.observe(folder, frame)
        if fields["phase"] != "battle" or detail["view"] != view:
            raise ValueError("未能确认操作视角")
        state = check(
            dict(event="state", run_id=frame["run_id"], frame_id=fid, t_ms=frame["t_ms"], **fields)
        )
        if view in ("drag", "direction"):
            centers[view] = vision.grid_center(state["calib_id"], tile)
        observations.append((state, detail, board))
    before, _, board = observations[0]
    after, detail, _ = observations[-1]
    times = [s["t_ms"] for s, _, _ in observations]
    if times != sorted(set(times)):
        raise ValueError("时标不连续")
    common = dict(run_id=before["run_id"], action_id=f"review-{ids[0]}")
    action = check(
        dict(
            **common,
            event="action",
            frame_id=ids[0],
            t_ms=times[0],
            type="deploy",
            operator=operator,
            tile=tile,
            direction=direction,
        )
    )
    card = next((c for c in before["cards"] if c["name"] == operator and c["available"]), None)
    if not card or not board or tile not in board["legal"].get(operator, []):
        raise ValueError("费用、空格或卡片条件不成立")
    dx, dy = dict(right=(1, 0), left=(-1, 0), up=(0, -1), down=(0, 1))[direction]
    x, y = centers["direction"]
    end = [x + distance * dx, y + distance * dy]
    if not all(0 <= n < w for n, w in zip(end, vision.size, strict=True)):
        raise ValueError("朝向超出战斗区")
    ox, oy = session["region"][:2]

    def absolute(point):
        return [point[0] + ox, point[1] + oy]

    evidence = compare_deploy(action, before, after, detail)
    status = "ok" if evidence["status"] == "confirmed" else "unknown"
    receipt = check(
        dict(
            **common,
            event="receipt",
            after_frame=ids[-1],
            t_ms=times[-1],
            status=status,
            reason="offline_visual_" + evidence["status"],
        )
    )
    return dict(
        mode="manual_review",
        source=vision.source,
        ids=ids,
        action=action,
        expected_device_segments=[
            [absolute(card["center"]), absolute(centers["drag"])],
            [absolute(centers["direction"]), absolute(end)],
        ],
        before=before,
        after=after,
        evidence=evidence,
        receipt=receipt,
    )
