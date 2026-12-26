"""Read-only foreground capture test. Run only on non-sensitive screens."""

import argparse
import json
from contextlib import closing
from pathlib import Path
from time import monotonic, sleep

import cv2
import numpy as np

from .capture import Window, bluestacks, bounds, q, windows
from .maa_capture import MaaWindow
from .recorder import Recorder


class ReadOnlyProbe:
    """Only the selected window, even when covered. No mouse-compatible guard."""

    def __init__(self, window):
        self.window = window
        self.rect = window.rect

    def guard(self):
        raise RuntimeError("diagnostics forbid input")

    def grab(self):
        w = self.window
        if q.CGEventSourceKeyState(q.kCGEventSourceStateCombinedSessionState, 53):
            raise RuntimeError("escape")
        if not any(
            v["kCGWindowNumber"] == w.wid
            and bluestacks(v)
            and v["kCGWindowOwnerPID"] == w.window["kCGWindowOwnerPID"]
            and bounds(v) == bounds(w.window)
            for v in windows()
        ):
            raise RuntimeError("window changed or missing")
        return w._capture()


def run(cls, wid, crop, folder, count, read_only):
    stats = dict(backend=cls.__name__, requested=count, ok=False)
    times = []
    try:
        with closing(cls(wid, crop)) as win:
            stats["mode"] = "window-only" if read_only else "foreground"
            rec = Recorder(ReadOnlyProbe(win) if read_only else win, folder)
            try:
                for i in range(count):
                    start = monotonic()
                    rec.frame()
                    elapsed = monotonic() - start
                    times.append(elapsed * 1000)
                    sleep(max(0, 0.1 - elapsed))
            finally:
                if rec.video is not None:
                    rec.video.release()
            stats["size"] = win.scale
            v = cv2.VideoCapture(str(folder / "run.mp4"))
            decoded = 0
            while True:
                ok, im = v.read()
                if not ok:
                    break
                decoded += 1
                stats["video_size"] = im.shape[1], im.shape[0]
            v.release()
            stats.update(decoded=decoded, ok=decoded == count)
            stats["first_ms"] = round(times[0], 2)
            stats["median_ms"], stats["p95_ms"] = (
                np.percentile(times[1:], [50, 95]).round(2).tolist()
            )
    except Exception as e:
        stats["error"] = str(e) or type(e).__name__
    stats["recorded"] = len(times)
    print(stats, flush=True)
    return stats


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("window", type=int)
    p.add_argument("folder", type=Path)
    p.add_argument("--crop", type=int, nargs=4, required=True)
    p.add_argument("--count", type=int, default=30)
    p.add_argument("--delay", type=float, default=5)
    p.add_argument(
        "--window-only",
        action="store_true",
        help="capture isolated window without input even if covered",
    )
    args = p.parse_args()
    if args.count < 2:
        p.error("at least two frames needed")
    args.folder.mkdir(parents=True, exist_ok=False)
    sleep(args.delay)
    results = [
        run(cls, args.window, args.crop, args.folder / cls.__name__, args.count, args.window_only)
        for cls in (MaaWindow, Window)
    ]
    (args.folder / "summary.json").write_text(json.dumps(results, indent=2))
    raise SystemExit(0 if all(r["ok"] for r in results) else 1)
