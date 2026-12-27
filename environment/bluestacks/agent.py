"""One JSON request per line. Only the attached agent sees and interprets the screen."""

import argparse
import json
import sys
from contextlib import closing, nullcontext
from datetime import datetime
from pathlib import Path
from threading import Thread
from time import sleep

import cv2

from .client import Game
from .platform_io import DEFAULT_CROP, choose_window, window_type
from .recorder import Recorder


def pixel(point, view, raw):
    if (
        not isinstance(point, list)
        or len(point) != 2
        or not all(type(v) is int and 0 <= v < limit for v, limit in zip(point, view))
    ):
        raise ValueError("point outside preview")
    return [int((v + 0.5) * n / k) for v, n, k in zip(point, raw, view)]


class GUI:
    def __init__(self, game, width=960):
        self.game = game
        self.width = width
        self.view = None
        self.fid = None
        self.rec = game.rec

    def observe(self):
        self.fid = None
        frame = self.game.observe()
        raw = self.game.reference
        h, w = raw.shape[:2]
        if abs(w / h - 16 / 9) > 0.04:
            raise RuntimeError("check 16:9 crop")
        self.view = (self.width, round(h * self.width / w))
        preview = cv2.resize(raw, self.view, interpolation=cv2.INTER_AREA)
        path = self.rec.folder / f"view-{frame['frame_id']:06d}.png"
        ok, encoded = cv2.imencode(".png", preview)
        if not ok:
            raise OSError("preview write failed")
        encoded.tofile(path)
        self.fid = frame["frame_id"]
        return dict(frame=self.fid, image=str(path), size=self.view)

    def request(self, cmd):
        if not isinstance(cmd, dict):
            raise ValueError("object expected")
        op = cmd.get("op")
        if op == "observe" and len(cmd) == 1:
            return self.observe()
        if (
            op == "wait"
            and set(cmd) == {"op", "ms"}
            and type(cmd["ms"]) is int
            and 0 <= cmd["ms"] <= 10000
        ):
            sleep(cmd["ms"] / 1000)
            return self.observe()
        if type(cmd.get("frame")) is not int or cmd["frame"] != self.fid:
            raise ValueError("request a fresh observation")
        if op == "crop" and set(cmd) == {"op", "frame", "box"}:
            box = cmd["box"]
            if not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box):
                raise ValueError("box requires x,y,width,height")
            x, y, w, h = box
            a, b = self.view
            if not (0 <= x < x + w <= a and 0 <= y < y + h <= b):
                raise ValueError("invalid crop")
            raw = self.game.reference
            h0, w0 = raw.shape[:2]
            part = raw[y * h0 // b : (y + h) * h0 // b, x * w0 // a : (x + w) * w0 // a]
            out = self.rec.folder / f"crop-{self.fid}-{x}-{y}-{w}-{h}.png"
            ok, encoded = cv2.imencode(".png", part)
            if not ok:
                raise OSError("crop write failed")
            encoded.tofile(out)
            return dict(frame=self.fid, image=str(out), box=box)
        required = {"op", "frame", "point"}
        if op == "drag":
            required.add("end")
        if (
            op not in ("drag", "click", "start")
            or not required <= set(cmd)
            or set(cmd) - required - ({"ms"} if op == "drag" else set())
        ):
            raise ValueError("unsupported action or fields")
        size = self.game.reference.shape[1::-1]
        start = pixel(cmd["point"], self.view, size)
        if op == "drag":
            end = pixel(cmd["end"], self.view, size)
        fid, self.fid = self.fid, None
        self.rec.log("agent_action", request=cmd, view=self.view)
        if op == "drag":
            receipt = self.game.drag(fid, start, end, cmd.get("ms", 350))
        elif op == "start":
            receipt = self.game.start_once(fid, start)
        else:
            receipt = self.game.click(fid, start)
        result = dict(
            status=receipt["status"],
            reason=receipt["reason"],
            source=fid,
            after=receipt["after_frame"],
            visual_feedback=receipt.get("visual_feedback"),
        )
        if not self.rec.stop.is_set():
            try:
                result.update(self.observe())
            except Exception as exc:
                result["observation_error"] = str(exc)
        return result


def monitor_input(rec):
    """Latch a guard failure during the interval between JSON requests."""
    while not rec.stop.wait(0.1):
        try:
            rec.window.guard()
        except Exception as exc:
            rec.stop.set()
            rec.log("guard_stop", reason=str(exc))
            return


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--window", type=int)
    p.add_argument("--crop", type=int, nargs=4, default=DEFAULT_CROP)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--record", action="store_true", help="also capture continuously")
    p.add_argument("--ttl-ms", type=int, default=15000)
    p.add_argument("--delay", type=float, default=0)
    p.add_argument(
        "--folder",
        type=Path,
        default=Path("runs") / datetime.now().strftime("gui-%Y%m%d-%H%M%S-%f"),
    )
    args = p.parse_args()
    sleep(args.delay)
    win = window_type()(choose_window(args.window), args.crop)
    with closing(win):
        win.guard()
        rec = Recorder(win, args.folder)
        watcher = None
        if args.execute and not args.record:
            watcher = Thread(target=monitor_input, args=(rec,), daemon=True)
            watcher.start()
        try:
            with rec if args.record else nullcontext():
                gui = GUI(Game(rec, armed=args.execute, max_age_ms=args.ttl_ms))
                print(json.dumps(dict(armed=args.execute, **gui.observe())), flush=True)
                for line in sys.stdin:
                    if rec.stop.is_set():
                        print(
                            json.dumps({"status": "stopped", "reason": "session_closed"}),
                            flush=True,
                        )
                        break
                    try:
                        cmd = json.loads(line)
                        if cmd == {"op": "stop"}:
                            break
                        reply = gui.request(cmd)
                    except (ValueError, TypeError) as exc:
                        reply = {"error": str(exc)}
                    print(json.dumps(reply, ensure_ascii=False), flush=True)
        finally:
            rec.stop.set()
            if watcher is not None:
                watcher.join(timeout=1)
            if not args.record and rec.video is not None:
                rec.video.release()


if __name__ == "__main__":
    main()
