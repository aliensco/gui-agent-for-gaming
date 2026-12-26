"""Capture the selected game window for local calibration, without input."""

import argparse
import json
from pathlib import Path
from time import sleep

import cv2

from .platform_io import window_type


def mac_bounds(window):
    from .capture import bounds

    return bounds(window.window)


def calibrate(window, target):
    image = window.grab()
    h, w = image.shape[:2]
    if image.std() < 1:
        raise RuntimeError("empty capture")
    target.mkdir(parents=True, exist_ok=False)
    _, _, width, height = window.rect
    meta = dict(
        window_id=window.wid,
        window=window.original if hasattr(window, "original") else mac_bounds(window),
        content=window.rect,
        image_size=[w, h],
        pixels_per_point=[w / width, h / height],
        aspect=w / h,
    )
    for i in range(2):
        if i:
            sleep(0.5)
            other = window.grab()
            meta["mean_abs_change"] = float(cv2.absdiff(image, other).mean())
        if not cv2.imwrite(str(target / f"preview{i}.png"), other if i else image):
            raise OSError("preview write failed")
    overlay = image.copy()
    for axis, length, scale in [(0, width, w / width), (1, height, h / height)]:
        for pt in range(0, length, 50):
            px = round(pt * scale)
            a, b = ((px, 0), (px, h - 1)) if axis == 0 else ((0, px), (w - 1, px))
            cv2.line(overlay, a, b, (0, 220, 255), 1)
            cv2.putText(
                overlay,
                str(pt),
                (a[0] + 3, a[1] + 18),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (0, 220, 255),
                2,
            )
    if not cv2.imwrite(str(target / "ruler.png"), overlay):
        raise OSError("ruler write failed")
    (target / "window.json").write_text(json.dumps(meta, indent=2))
    return meta


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("window", type=int)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--crop", type=int, nargs=4, default=[0] * 4, metavar=("L", "T", "R", "B"))
    parser.add_argument("--backend", choices=["native", "quartz", "maa"], default="native")
    args = parser.parse_args()
    print("5 秒内切回蓝叠。只采集游戏画面，请避开登录和账号页面。")
    sleep(5)
    from contextlib import closing

    backend = window_type(args.backend)
    with closing(backend(args.window, args.crop)) as window:
        print(calibrate(window, args.folder))
