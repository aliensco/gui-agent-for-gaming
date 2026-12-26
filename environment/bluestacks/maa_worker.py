"""Standalone, screenshot-only MaaFramework process. Never import cv2 here."""

import os
import socket
import sys

import Quartz as q
from AppKit import NSRunningApplication
from maa.controller import MacOSController
from maa.define import MaaMacOSInputMethodEnum
from maa.toolkit import Toolkit


def serve(wid, fd):
    if not q.CGPreflightScreenCaptureAccess():
        raise RuntimeError("screen recording permission missing")
    info = next(
        w
        for w in q.CGWindowListCopyWindowInfo(q.kCGWindowListOptionOnScreenOnly, 0)
        if w["kCGWindowNumber"] == wid
    )
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(info["kCGWindowOwnerPID"])
    if not app or app.bundleIdentifier() != "com.now.gg.BlueStacks":
        raise RuntimeError("unexpected capture target")
    with socket.socket(fileno=fd) as pipe:
        if not Toolkit.init_option(f"runs/fw-worker/{os.getpid()}"):
            raise RuntimeError("MaaToolkit initialization failed")
        ctrl = MacOSController(wid, input_method=MaaMacOSInputMethodEnum.Null)
        if (
            not ctrl.set_screenshot_use_raw_size(True)
            or not ctrl.post_connection().wait().succeeded
        ):
            raise RuntimeError("MaaFramework connection failed")
        while pipe.recv(1) == b"F":
            job = ctrl.post_screencap().wait()
            if not job.succeeded:
                raise RuntimeError("MaaFramework capture failed")
            image = job.get()
            if (
                image is None
                or image.ndim != 3
                or image.shape[2] != 3
                or image.dtype.name != "uint8"
            ):
                raise RuntimeError("unexpected image format")
            pipe.sendall(f"{image.shape[0]} {image.shape[1]}\n".encode())
            pipe.sendall(image.tobytes())
        del ctrl


if __name__ == "__main__":
    serve(int(sys.argv[1]), int(sys.argv[2]))
