"""单局可选的短轮询和无损存帧。保留原始图像与日志字段。"""

import time
from contextlib import contextmanager
from types import MethodType
from unittest.mock import patch

import cv2

from ark.pilot import digest

FAST_INTERVAL = 0.035


def encode(im):
    ok, data = cv2.imencode(
        ".png",
        im,
        [cv2.IMWRITE_PNG_COMPRESSION, 1, cv2.IMWRITE_PNG_STRATEGY, cv2.IMWRITE_PNG_STRATEGY_RLE],
    )
    if not ok:
        raise OSError("PNG 编码失败")
    return data.tobytes()


def write_frame(path, im, start):
    data = encode(im)
    path.write_bytes(data)
    return dict(
        image=path.name, sha256=digest(data), capture_ms=round((time.monotonic() - start) * 1000)
    )


def save(trial, im, name):
    trial.number += 1
    path = trial.root / f"{trial.number:03d}-{name}.png"
    info = write_frame(path, im, trial.fresh)
    trial.latest = path
    trial.log("frame", **info)


@contextmanager
def sampling(trial, *, interval=FAST_INTERVAL, rle=True):
    """只改这一局。interval 以秒计，设为 trial.sample_interval 可单测编码。"""
    if not 0 < interval <= 1:
        raise ValueError("采样间隔应在 (0, 1] 秒内")
    with patch.object(trial, "sample_interval", interval):
        if rle:
            with patch.object(trial, "save_frame", MethodType(save, trial)):
                yield
        else:
            yield
