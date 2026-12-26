"""macOS window coordinates are points. Images and calibration are pixels."""

import cv2
import numpy as np
import Quartz as q
from AppKit import NSRunningApplication, NSWorkspace


def windows():
    return q.CGWindowListCopyWindowInfo(
        q.kCGWindowListOptionOnScreenOnly | q.kCGWindowListExcludeDesktopElements, 0
    )


def bounds(w):
    b = w["kCGWindowBounds"]
    return tuple(int(b[k]) for k in ("X", "Y", "Width", "Height"))


def bluestacks(w):
    if w["kCGWindowLayer"] != 0:
        return False
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(w["kCGWindowOwnerPID"])
    return app is not None and app.bundleIdentifier() == "com.now.gg.BlueStacks"


def desktop(rect, size, point):
    x, y, w, h = rect
    u, v = point
    if not (0 <= u < size[0] and 0 <= v < size[1]):
        raise ValueError("outside content")
    return (x + u * w / size[0], y + v * h / size[1])


def transparent_overlay(win, rect, player_pid):
    """Ignore only verified empty Dock or BlueStacks control layers."""
    player_layer = win["kCGWindowOwnerPID"] == player_pid and win["kCGWindowLayer"] == 3
    if not player_layer and not is_dock(win):
        return False
    return empty_pixels(win, rect)


def is_dock(win):
    if win["kCGWindowLayer"] != 20 or win.get("kCGWindowName") != "Dock":
        return False
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(win["kCGWindowOwnerPID"])
    return bool(app and app.bundleIdentifier() == "com.apple.dock")


def empty_pixels(win, rect):
    x, y, w, h = rect
    img = q.CGWindowListCreateImage(
        ((x, y), (w, h)),
        q.kCGWindowListOptionIncludingWindow,
        win["kCGWindowNumber"],
        q.kCGWindowImageBoundsIgnoreFraming,
    )
    if not img or q.CGImageGetAlphaInfo(img) != q.kCGImageAlphaPremultipliedFirst:
        return False
    data = q.CGDataProviderCopyData(q.CGImageGetDataProvider(img))
    return not np.frombuffer(data, np.uint8).any()


class Window:
    def __init__(self, wid, crop):
        self.wid = wid
        self.window = next(
            (w for w in windows() if bluestacks(w) and w["kCGWindowNumber"] == wid), None
        )
        if self.window is None:
            raise RuntimeError("BlueStacks window missing or hidden")
        x, y, w, h = bounds(self.window)
        left, t, r, b = crop
        if min(crop) < 0 or left + r >= w or t + b >= h:
            raise ValueError("invalid crop")
        self.rect = x + left, y + t, w - left - r, h - t - b
        self.scale = None

    def guard(self):
        if q.CGEventSourceKeyState(q.kCGEventSourceStateCombinedSessionState, 53):
            raise RuntimeError("escape")
        pid = self.window["kCGWindowOwnerPID"]
        if NSWorkspace.sharedWorkspace().frontmostApplication().processIdentifier() != pid:
            raise RuntimeError("lost focus")
        x, y, w, h = self.rect
        for win in windows():
            if win["kCGWindowNumber"] == self.wid:
                if bounds(win) != bounds(self.window) or win["kCGWindowOwnerPID"] != pid:
                    raise RuntimeError("window changed")
                return
            a, b, c, d = bounds(win)
            if (
                win.get("kCGWindowAlpha", 1) > 0
                and a < x + w
                and b < y + h
                and a + c > x
                and b + d > y
            ):
                if not transparent_overlay(win, self.rect, pid):
                    raise RuntimeError("obstructed")
        raise RuntimeError("window missing")

    def grab(self):
        self.guard()
        image = self._capture()
        self.guard()
        return image

    def close(self):
        pass

    def _capture(self):
        if not q.CGPreflightScreenCaptureAccess():
            raise RuntimeError("screen recording permission missing")
        x, y, w, h = self.rect
        im = q.CGWindowListCreateImage(
            ((x, y), (w, h)),
            q.kCGWindowListOptionIncludingWindow,
            self.wid,
            q.kCGWindowImageBoundsIgnoreFraming,
        )
        if im is None or q.CGImageGetBitsPerPixel(im) != 32:
            raise RuntimeError("capture failed")
        size = q.CGImageGetWidth(im), q.CGImageGetHeight(im)
        if self.scale and size != self.scale:
            raise RuntimeError("scale changed")
        self.scale = size
        data = q.CGDataProviderCopyData(q.CGImageGetDataProvider(im))
        rows = np.frombuffer(data, np.uint8).reshape(size[1], q.CGImageGetBytesPerRow(im))
        return cv2.cvtColor(rows[:, : size[0] * 4].reshape(size[1], size[0], 4), cv2.COLOR_BGRA2BGR)


if __name__ == "__main__":
    print("screen", q.CGPreflightScreenCaptureAccess(), "mouse", q.CGPreflightPostEventAccess())
    for win in windows():
        if bluestacks(win):
            print(win["kCGWindowNumber"], win["kCGWindowOwnerName"], bounds(win))
