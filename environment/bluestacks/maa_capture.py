"""ScreenCaptureKit backend for the existing guarded Recorder and Mouse."""

import socket
import subprocess
import sys
from pathlib import Path

import numpy as np

from .capture import Window, bounds


class MaaWindow(Window):
    def __init__(self, wid, crop):
        super().__init__(wid, crop)
        self.crop = crop
        self.pipe, child = socket.socketpair()
        self.pipe.settimeout(10)
        with child:
            self.worker = subprocess.Popen(
                [
                    sys.executable,
                    str(Path(__file__).with_name("maa_worker.py")),
                    str(wid),
                    str(child.fileno()),
                ],
                pass_fds=(child.fileno(),),
            )
        self.reader = self.pipe.makefile("rb")

    def close(self):
        self.reader.close()
        self.pipe.close()
        try:
            self.worker.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.worker.terminate()
            self.worker.wait()

    def _capture(self):
        self.pipe.sendall(b"F")
        header = self.reader.readline(64)
        if not header:
            raise RuntimeError("MaaFramework worker exited")
        h, w = map(int, header.split())
        if (w, h) != bounds(self.window)[2:]:
            raise RuntimeError("MaaFramework geometry changed, rebind window")
        data = self.reader.read(w * h * 3)
        if len(data) != w * h * 3:
            raise RuntimeError("incomplete frame")
        left, t, r, b = self.crop
        image = np.frombuffer(data, np.uint8).reshape(h, w, 3)[t : h - b, left : w - r].copy()
        self.scale = image.shape[1], image.shape[0]
        return image
