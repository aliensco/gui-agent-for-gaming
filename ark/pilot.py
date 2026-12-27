"""单次 1-7 现场标定与部署。专用 Android 端执行器。无自动循环、无付费资源。"""

import argparse
import ctypes
import hashlib
import json
import math
import os
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np

from ark.brain import _Session, _snapshot
from ark.cloud import client_for
from ark.connection import CN, adb_path, command, local_serials
from ark.formation import compare
from ark.observe import foreground

SERIAL = "emulator-5554"
PREFIX = ("-s", SERIAL)
REF = "1c2d3144f1ad3a8b4b64704c455855c3bbd365f7821aa3bf64a938352a9e2b7f"
LOAD_SECONDS = 60
PLAN_SECONDS = 28
DIAMOND_TOLERANCE = 32
FACING = {"right": (165, 0), "left": (-165, 0), "up": (0, -165), "down": (0, 165)}
SITES = {
    "2,3": "ground",
    "1,3": "ground",
    "2,2": "ground",
    "2,4": "ground",
    "1,2": "high",
    "1,4": "high",
    "2,1": "high",
    "2,5": "high",
}
NAMES = (
    "史尔特尔",
    "艾雅法拉",
    "塞雷娅",
    "夜莺",
    "风笛",
    "玛恩纳",
    "棘刺",
    "桃金娘",
    "煌",
    "流明",
    "山",
    "能天使",
)
HIGH = {"艾雅法拉", "夜莺", "流明", "能天使"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def must(ok, reason):
    if not ok:
        raise ValueError(reason)


def center(x, y, side=False, high=False):
    """公开地形与相机几何，只给出假设。只有本图 720p 锚点符合时采用。"""
    cx, cy, cz = (0.59750986, -5.31, -8.64210816) if side else (0, -4.81, -7.76)
    X, Y, Z = x - 5 - cx, 3 - y - cy, -0.4 * int(high) - cz
    a = math.radians(10 if side else 0)
    u, z = X * math.cos(a) + Z * math.sin(a), Z * math.cos(a) - X * math.sin(a)
    d = (Y + math.sqrt(3) * z) / 2
    f = 360 / math.tan(math.radians(20))
    return round(640 + f * u / d), round(360 - f * (math.sqrt(3) * Y - z) / (2 * d))


def anchors(im):
    must(im.shape == (720, 1280, 3), "非 720P")

    def count(x, y, red):
        b, g, r = [
            v.astype(int) for v in cv2.split(im[max(0, y - 79) : y + 71, max(0, x - 84) : x + 84])
        ]
        if red:
            mask = (r > 110) & (r > g + 48) & (r > b + 42)
        else:
            mask = (b > 110) & (b > r + 58) & (g > r + 18)
        return int(mask.sum())

    blue = count(*center(0, 3), False)
    reds = [count(*center(10, y), True) for y in (1, 3, 5)]
    white = im[:106, 1180:].min(axis=2)
    return dict(
        blue=blue,
        red=reds,
        white=int((white > 205).sum()),
        map_ok=blue > 140 and sum(x > 140 for x in reds) >= 2,
    )


def face_geometry(im, dest):
    """全图搜索唯一闭合的白色选向框。目标坐标只参与最后的偏移比较。"""
    must(im.shape == (720, 1280, 3), "非 720P")
    bright = cv2.inRange(im, (210, 210, 210), (255, 255, 255))
    closed = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    near = cv2.dilate(bright, np.ones((7, 7), np.uint8))
    candidates = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if not 65_000 <= area <= 145_000:
            continue
        vertices = cv2.approxPolyDP(contour, 0.03 * cv2.arcLength(contour, True), True)
        if len(vertices) != 4 or not cv2.isContourConvex(vertices):
            continue
        if abs(cv2.contourArea(vertices) - area) > 0.06 * area:
            continue
        corners = vertices.reshape(4, 2)
        other = np.roll(corners, 1, axis=0)
        # 排除普通矩形、空缺的边和只在局部出现的高亮文字。
        if np.abs(other - corners).min() < 105:
            continue
        edges = np.rint(np.linspace(corners, other, 80)).astype(int)
        coverage = (near[edges[:, :, 1], edges[:, :, 0]] > 0).mean(axis=0)
        if coverage.min() >= 0.9:
            candidates.append(corners)
    must(len(candidates) == 1, "未发现唯一完整的选向菱形")
    corners = candidates[0]
    midpoint = corners.mean(axis=0)
    offset = math.dist(midpoint, dest)
    return dict(
        corners=corners.tolist(),
        midpoint=midpoint.tolist(),
        requested=list(dest),
        offset_px=round(offset, 3),
        limit_px=DIAMOND_TOLERANCE,
        aligned=offset <= DIAMOND_TOLERANCE,
    )


def now():
    return datetime.now(UTC).isoformat()


class Pilot:
    stage = "1-7"

    def __init__(self, root, ref, key_file):
        self.root = Path(root)
        self.ref = Path(ref)
        must(digest(self.ref.read_bytes()) == REF, "非本次核准编队")
        self.adb = adb_path()
        must(local_serials(self.adb) == [SERIAL], "需要单开雷电")
        self.focus = foreground(self.adb, SERIAL, CN)
        must("com.u8.sdk.U8UnityContext" in self.focus, "不在客户端")
        self.model = _Session(client_for(key_file, 15), 15, 8)
        self.model.preflight()
        self.t0 = time.monotonic()
        self.ticket = None
        self.held = None
        self.used = set()
        self.actions = []
        self.number = 0
        self.proc = None
        self.halt = threading.Event()
        self.lock = threading.Lock()
        self.root.mkdir(exist_ok=False, parents=True)
        self.log(
            "setup",
            stage=self.stage,
            stage_source="operator_confirmed" if self.stage == "1-7" else "reviewed_map_selection",
            resolution=[1280, 720],
            mode="supervised-pilot" if self.stage == "1-7" else "transfer-pilot",
            group_trial=False,
            reference=REF,
            serial=SERIAL,
            note="Codex 通过真实画面选择候选，DeepSeek 读图决策，本机 ADB 执行。"
            if self.stage == "1-7"
            else "人工预设地形候选，程序实时看图调用 P/E，ADB 执行。",
        )

    def log(self, event, **data):
        with self.lock:
            entry = dict(
                t_ms=round(1000 * (time.monotonic() - self.t0)), utc=now(), event=event, **data
            )
            with (self.root / "events.jsonl").open("a", encoding="utf8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def check(self):
        if os.name == "nt" and ctypes.windll.user32.GetAsyncKeyState(0x7B) & 0x8000:
            self.halt.set()
        must(not self.halt.is_set() and not (self.root / "STOP").exists(), "停止信号")
        must(time.monotonic() - self.t0 < 420, "超时")
        must(foreground(self.adb, SERIAL, CN) == self.focus, "前台变化")
        if self.proc is not None:
            must(self.proc.poll() is None, "录像进程已结束，停止输入")

    def shot(self, name):
        self.check()
        start = time.monotonic()
        raw = command(self.adb, *PREFIX, "exec-out", "screencap", timeout=5)
        must(
            len(raw) == 1280 * 720 * 4 + 16
            and tuple(np.frombuffer(raw[:12], "<u4")) == (1280, 720, 1),
            "画面尺寸变更",
        )
        im = cv2.cvtColor(
            np.frombuffer(raw[16:], np.uint8).reshape(720, 1280, 4), cv2.COLOR_RGBA2BGR
        )
        self.check()
        self.number += 1
        path = self.root / f"{self.number:03d}-{name}.png"
        data = cv2.imencode(".png", im, [cv2.IMWRITE_PNG_COMPRESSION, 2])[1].tobytes()
        path.write_bytes(data)
        self.latest = path
        self.fresh = start
        meters = anchors(im)
        self.log("frame", image=path.name, sha256=digest(data), anchors=meters)
        print(path.name, meters, flush=True)
        return im

    def _send(self, kind, coords, reason):
        self.check()
        must(self.proc and self.proc.poll() is None, "须先录像")
        must(time.monotonic() - self.fresh < 3, "帧过期，需重新观察")
        must(
            all(0 <= v < (1280 if i % 2 == 0 else 720) for i, v in enumerate(coords[:4])),
            "坐标越界",
        )
        self.log("dispatch", kind=kind, params=coords, reason=reason, frame=self.latest.name)
        command(self.adb, *PREFIX, "shell", "input", kind, *map(str, coords), timeout=5)
        self.log("returned", kind=kind, reason=reason)

    def record(self):
        settings = json.loads(
            (self.adb.parent / "vms/config/leidian0.config").read_text(encoding="utf-8-sig")
        )
        self.video = Path(settings["statusSettings.sharedPictures"]) / (
            "ark" + self.stage.replace("-", "") + "-" + str(time.time_ns()) + ".mp4"
        )
        must(self.video.parent.is_dir() and not self.video.exists(), "录像路径异常")
        args = [
            "shell",
            "screenrecord",
            "--time-limit",
            "180",
            "--bit-rate",
            "5200000",
            "/mnt/shared/Pictures/" + self.video.name,
        ]
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("ADB_", "ANDROID_ADB_", "DEEPSEEK_"))
        }
        self.proc = subprocess.Popen(
            [str(self.adb), *PREFIX, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            stdin=subprocess.DEVNULL,
        )
        self.log("recording", video=self.video.name, limit_seconds=180)
        for _ in range(18):
            time.sleep(0.3)
            if self.video.exists() and self.video.stat().st_size > 2000:
                break
        must(self.video.exists() and self.video.stat().st_size > 2000, "未录到准备页")
        self.check()
        pid = command(self.adb, *PREFIX, "shell", "pidof", "screenrecord").decode().strip()
        must(pid.isdigit(), "录制进程不唯一")
        self.pid = pid
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        while not self.halt.wait(0.85):
            try:
                self.check()
            except Exception as exc:
                self.log("guard_stop", reason=type(exc).__name__)
                self.halt.set()
                self.stop_video()
                break

    def stop_video(self):
        if not self.proc or self.proc.poll() is not None or not hasattr(self, "pid"):
            return
        # 仅正常结束本会话创建的录屏，保留 MP4 索引。
        current = command(self.adb, *PREFIX, "shell", "pidof", "screenrecord").decode().strip()
        if self.pid.isdigit() and self.pid in current.split():
            args = command(self.adb, *PREFIX, "shell", "ps", "-o", "ARGS", "-p", self.pid).decode(
                errors="ignore"
            )
            if self.video.name in args and "screenrecord" in args:
                command(self.adb, *PREFIX, "shell", "kill", "-2", self.pid)

    def begin(self):
        self.ticket = None
        must(self.proc is None, "仅一次开始")
        original = cv2.imdecode(np.frombuffer(self.ref.read_bytes(), np.uint8), 1)
        must(compare(original, self.shot("before"))["matches_reference"], "编队不符")
        self.record()
        im = self.shot("formation")
        must(compare(original, im)["matches_reference"], "编队或蓝色 PLAN 不符")
        self._send("tap", (1102, 513), "one_practice")
        deadline = time.monotonic() + LOAD_SECONDS
        while time.monotonic() < deadline:
            time.sleep(0.32)
            im = self.shot("load")
            a = anchors(im)
            if a["map_ok"] and a["white"] > 100:
                time.sleep(2.4)
                im = self.shot("battle")
                a = anchors(im)
                if a["map_ok"] and a["white"] > 100 and time.monotonic() < deadline:
                    self._send("tap", (1220, 52), "pause_calibration")
                    time.sleep(0.38)
                    self.shot("paused")
                    return
        self.halt.set()
        self.log("no_battle", timeout_s=LOAD_SECONDS)
        raise ValueError("等待战斗画面超时，本次演习停止输入")

    def toggle(self, kind):
        self.ticket = None
        im = self.shot("check")
        m = anchors(im)
        must(m["map_ok"] and m["white"] > 45 and self.held is None, "无地图锚点或处于朝向阶段")
        self._send("tap", (1120, 50) if kind == "speed" else (1220, 52), kind)
        time.sleep(0.28)
        return self.shot("after-" + kind)

    def decide(self, options):
        self.ticket = None
        must(self.held is None and len(self.actions) < 4, "未完成朝向或超出标定数量")
        im = self.shot("decision")
        observed_at = self.fresh
        must(anchors(im)["map_ok"], "未匹配 1-7 红蓝门")
        choices = []
        for item in options:
            name, x, tile, face = item.split(":")
            must(
                name in NAMES and tile in SITES and face in FACING and 35 <= int(x) <= 1245,
                "候选超界",
            )
            must(
                (name in HIGH) == (SITES[tile] == "high") and tile not in self.used,
                "层级或占用错误",
            )
            choices.append(dict(operator=name, x=int(x), tile=tile, direction=face))
        must(0 < len(choices) <= 8, "无候选")
        ctx = dict(
            stage="1-7",
            tiles="左上为零，格式 列,行。蓝门0,3。道路汇合2,3，3,3是装置。",
            choices=choices,
            dispatched=self.actions,
            task="从候选中作一次部署决策",
        )
        task = (
            "你是明日方舟战场决策器。用当前截图和视觉得出的候选，优先在所有道路汇合点放"
            "可负担的地面阻挡并尽早补远程火力，理智、弹窗或非战斗画面必须等待。"
            "费用会随时间恢复，暂停界面仍属于战斗。候选中的 x 仅是屏幕卡片横坐标。"
            "只返回 JSON，pick 为候选从 1 开始的整数编号，无法部署填 0，"
            "cost 和 kills 为观察到的当前部署费和击杀数字，不清楚填 null，"
            "reason 为不超过 45 字的战术依据。"
        )
        trace = {}
        response = self.model._query({"planner": (task, "")}, _snapshot(self.latest), ctx, trace)[
            "planner"
        ]
        self.log("decision", trace=trace, context=ctx, response=response, image=self.latest.name)
        print(response, flush=True)
        pick = response.get("pick")
        must(type(pick) is int and 1 <= pick <= len(choices), "模型没有选出可用提案")
        must(time.monotonic() - observed_at < PLAN_SECONDS, "决策图已过期")
        self.ticket = (choices[pick - 1], im, observed_at)
        print("selected", choices[pick - 1], flush=True)

    def place(self):
        ticket, self.ticket = self.ticket, None
        must(ticket is not None and self.held is None, "缺少提案")
        a, ref, tick = ticket
        must(time.monotonic() - tick < PLAN_SECONDS, "提案过期")
        im = self.shot("pre-drop")
        x = a["x"]
        must(time.monotonic() - tick < PLAN_SECONDS and anchors(im)["map_ok"], "提案过期或地图已变")
        delta = cv2.absdiff(im[638:708, x - 32 : x + 32], ref[638:708, x - 32 : x + 32]).mean()
        must(delta < 42, "卡片已变化")
        dest = center(*map(int, a["tile"].split(",")), side=True, high=a["operator"] in HIGH)
        try:
            self._send("swipe", (x, 668, *dest, 520), "place-" + a["operator"])
            time.sleep(0.28)
            self.shot("direction")
            self.held = (a, dest)
        except BaseException:
            self.halt.set()
            raise

    def face(self):
        self.ticket = None
        must(self.held is not None, "缺少部署")
        pending, self.held = self.held, None
        try:
            self._finish_face(*pending)
        except BaseException:
            # 未知落点不再试滑、点击取消或重新生成提案。
            self.halt.set()
            raise

    def _finish_face(self, a, dest):
        x, y = dest
        im = self.shot("pre-face")
        geometry = face_geometry(im, dest)
        self.log("face_geometry", **geometry)
        must(geometry["aligned"], "选向菱形中心偏离提案，停止输入")
        # 在第二个独立观察中重新核对选向菱形的亮边。
        pixels = im[y - 140 : y + 140, x - 140 : x + 140].min(axis=2)
        yy, xx = np.indices(pixels.shape)
        distance = np.abs(yy - 140) + np.abs(xx - 140)
        must(int(((distance > 55) & (distance < 165) & (pixels > 192)).sum()) > 230, "缺少方向框")
        dx, dy = FACING[a["direction"]]
        self._send("swipe", (x, y, x + dx, y + dy, 390), "direction-" + a["direction"])
        self.actions.append(a)
        self.used.add(a["tile"])
        time.sleep(0.45)
        self.shot("feedback")

    def close(self):
        self.halt.set()
        if not self.proc:
            return
        try:
            self.stop_video()
            self.proc.wait(15)
        except Exception as exc:
            print("video finalize", type(exc).__name__, flush=True)
        self.log(
            "end",
            dispatched=self.actions,
            api_calls=self.model.calls,
            api_micro=self.model.cost_micro_cny,
            video=self.video.name,
        )
        print(self.video.name, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--one-practice", action="store_true", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--ref", type=Path, required=True)
    p.add_argument("--key-file", type=Path, required=True)
    a = p.parse_args()
    pilot = Pilot(a.out, a.ref, a.key_file)
    try:
        while not pilot.halt.is_set():
            parts = input("pilot> ").strip().split()
            if not parts:
                continue
            op = parts[0]
            if op == "end":
                break
            try:
                if op == "start":
                    pilot.begin()
                elif op == "look":
                    pilot.shot("view")
                elif op in ("pause", "resume", "speed"):
                    pilot.toggle(op)
                elif op == "plan":
                    pilot.decide(parts[1:])
                elif op == "drop":
                    pilot.place()
                elif op == "face":
                    pilot.face()
                else:
                    print("unknown")
            except Exception as exc:
                pilot.ticket = None
                if pilot.held is not None:
                    pilot.held = None
                    pilot.halt.set()
                pilot.log("rejected", kind=op, error=type(exc).__name__, reason=str(exc)[:125])
                print("stopped", type(exc).__name__, str(exc)[:125], flush=True)
    finally:
        pilot.close()


if __name__ == "__main__":
    main()
