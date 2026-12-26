import argparse
import json
from contextlib import closing
from pathlib import Path
from threading import Event, RLock, Thread
from time import monotonic, sleep

import cv2

from .platform_io import window_type


class Recorder:
    def __init__(self, window, folder, fps=10):
        self.window, self.folder, self.fps = window, Path(folder), fps
        self.folder.mkdir(parents=True, exist_ok=False)
        self.lock, self.stop = RLock(), Event()
        self.start = monotonic()
        self.n, self.error, self.video = 0, None, None

    def log(self, event, **fields):
        with self.lock:
            row = dict(
                run_id=self.folder.name,
                event=event,
                t_ms=int((monotonic() - self.start) * 1000),
                **fields,
            )
            with (self.folder / "events.jsonl").open("a", encoding="utf-8") as f:
                print(json.dumps(row, ensure_ascii=False), file=f)
            return row

    def frame(self, view="unclassified"):
        with self.lock:
            if self.stop.is_set():
                raise RuntimeError("recording stopped")
            im = self.window.grab()
            size = im.shape[1], im.shape[0]
            video_size = tuple(v + v % 2 for v in size)
            if self.video is None:
                self.video = cv2.VideoWriter(
                    str(self.folder / "run.mp4"),
                    cv2.VideoWriter_fourcc(*"mp4v"),
                    self.fps,
                    video_size,
                )
                if not self.video.isOpened():
                    raise RuntimeError("video encoder unavailable")
                self.log(
                    "capture_config",
                    rect=self.window.rect,
                    size=size,
                    video_size=video_size,
                    fps=self.fps,
                    backend=type(self.window).__name__,
                )
            self.n += 1
            name = f"{self.n:06}.jpg"
            ok, encoded = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 95])
            if not ok:
                raise OSError("frame write failed")
            encoded.tofile(self.folder / name)
            if video_size != size:
                im = cv2.copyMakeBorder(im, 0, size[1] % 2, 0, size[0] % 2, cv2.BORDER_CONSTANT)
            self.video.write(im)
            return self.log("frame", frame_id=self.n, image=name, size=size, view=view)

    def loop(self):
        try:
            while not self.stop.is_set():
                t = monotonic()
                self.frame()
                self.stop.wait(max(0, 1 / self.fps - (monotonic() - t)))
        except Exception as e:
            self.error = e
            self.stop.set()
            self.log("stop", reason=str(e))

    def __enter__(self):
        self.thread = Thread(target=self.loop)
        self.thread.start()
        return self

    def __exit__(self, kind, value, tb):
        self.stop.set()
        self.thread.join()
        if self.video is not None:
            self.video.release()
        if not kind and self.error:
            raise self.error


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("window", type=int)
    p.add_argument("folder")
    p.add_argument("--crop", type=int, nargs=4, required=True, metavar=("L", "T", "R", "B"))
    p.add_argument("--seconds", type=float, default=15)
    p.add_argument("--backend", choices=["native", "quartz", "maa"], default="native")
    args = p.parse_args()
    print("5 秒内切换到 BlueStacks Air 游戏窗口，按住 Esc 停止")
    sleep(5)

    backend = window_type(args.backend)
    with closing(backend(args.window, args.crop)) as win, Recorder(win, args.folder) as rec:
        rec.stop.wait(args.seconds)
