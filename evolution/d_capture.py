"""MuMu 0 的无损读帧。只在当前演习进程启用，临时文件读完即清除。"""

from pathlib import Path
from struct import Struct
from tempfile import NamedTemporaryFile
from time import monotonic

import cv2
import numpy as np

from ark.connection import decode_png

SHARE = (
    Path.home() / "Library/Application Support/com.netease.mumu.nemux/MuMuPlayerShared.localized"
)
ANDROID = "/mnt/shared/MuMu12Shared"
HEADER = Struct("<4I")
SIZE = HEADER.size + 1280 * 720 * 4


class BrokenFrame(ValueError):
    """传输格式不确定时禁止复用旧帧。"""


def decode_raw(data):
    if len(data) != SIZE or HEADER.unpack_from(data) != (1280, 720, 1, 1):
        raise BrokenFrame("原始帧尺寸、颜色格式或字节数异常")
    rgba = np.frombuffer(data, np.uint8, offset=HEADER.size).reshape(720, 1280, 4)
    image = cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)
    if max(cv2.meanStdDev(image)[1].ravel()) < 4:
        raise ValueError("画面无法解码或黑屏")
    return image


def shared_frame(device, folder=SHARE):
    # 每次新建空文件并从同一文件描述符读。写入中断、旧文件或路径不对应均不能通过。
    # Windows 下让写入端可以再次打开文件。退出 with 时仍自动删除，异常也会清理。
    with NamedTemporaryFile(prefix=".ark-frame-", dir=folder, delete_on_close=False) as temp:
        path = ANDROID + "/" + Path(temp.name).name
        cmd = f"test -f {path} && screencap | dd of={path} bs=64k 2>/dev/null && echo complete"
        if device.shell(cmd).strip() != "complete":
            raise BrokenFrame("未收到写入回执")
        return decode_raw(temp.read(SIZE + 1))


def capture(device, mode):
    if mode == "shared":
        return shared_frame(device)
    if mode == "raw":
        return decode_raw(device.exec_out("screencap", decode=False))
    if mode == "png":
        image = decode_png(device.exec_out("screencap -p", decode=False))
        if image.shape != (720, 1280, 3):
            raise BrokenFrame("PNG 分辨率变化")
        return image
    raise ValueError("未知读帧方式")


class Capture:
    """外层负责前后台、演习标志和关卡校验。只有传输失败时才切换通道再读新帧。"""

    def __init__(self, trial):
        self.trial = trial
        self.mode = "shared" if SHARE.is_dir() else "raw"

    def read(self, name):
        trial = self.trial
        while True:
            begin = monotonic()
            try:
                im = capture(trial.device, self.mode)
            except (BrokenFrame, OSError) as exc:
                if self.mode == "png":
                    raise
                trial.check()
                trial.log("capture_fallback", mode=self.mode, error=type(exc).__name__)
                self.mode = "raw" if self.mode == "shared" else "png"
                continue
            trial.log(
                "pixels", purpose=name, mode=self.mode, ms=round(1000 * (monotonic() - begin), 2)
            )
            return im
