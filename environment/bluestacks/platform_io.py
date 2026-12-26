"""Platform selection shared by C's GUI and the semantic live session."""

import sys

DEFAULT_CROP = (0, 0, 0, 0) if sys.platform == "win32" else (0, 32, 32, 0)


def available():
    if sys.platform == "win32":
        from .win32_backend import players

        return players()
    if sys.platform == "darwin":
        from .capture import bluestacks, bounds, windows

        return {
            w["kCGWindowNumber"]: bounds(w)
            for w in windows()
            if bluestacks(w) and bounds(w)[2] > bounds(w)[3] >= 300
        }
    raise RuntimeError("Live capture requires Windows or macOS")


def choose_window(wid):
    if wid is not None:
        return wid
    candidates = list(available())
    if len(candidates) != 1:
        raise RuntimeError("请打开唯一的蓝叠横屏窗口，或用 --window 指定窗口号")
    return candidates[0]


def window_type(backend="native"):
    if sys.platform == "darwin":
        if backend == "maa":
            from .maa_capture import MaaWindow

            return MaaWindow
        if backend in ("quartz", "native"):
            from .capture import Window

            return Window
    if sys.platform == "win32" and backend in ("native", "win32"):
        from .win32_backend import Window

        return Window
    raise RuntimeError(f"Unsupported backend {backend} on {sys.platform}")


def Mouse(rec):
    if sys.platform == "win32":
        from .win32_backend import Mouse as Driver
    elif sys.platform == "darwin":
        from .mouse import Mouse as Driver
    else:
        raise RuntimeError("No desktop input on this platform")
    return Driver(rec)


def desktop(rect, size, point):
    x, y, w, h = rect
    u, v = point
    if not (0 <= u < size[0] and 0 <= v < size[1]):
        raise ValueError("outside content")
    if sys.platform == "win32":
        return x + int(u * w / size[0]), y + int(v * h / size[1])
    return x + u * w / size[0], y + v * h / size[1]
