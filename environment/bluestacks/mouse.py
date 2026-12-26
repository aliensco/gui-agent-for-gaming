from time import monotonic, sleep

import Quartz as q

from .capture import desktop


class Mouse:
    def __init__(self, recorder):
        self.rec = recorder

    def gesture(self, start, end=None, duration=0.35):
        win = self.rec.window
        a = desktop(win.rect, win.scale, start)
        b = desktop(win.rect, win.scale, end if end is not None else start)
        if not q.CGPreflightPostEventAccess():
            raise RuntimeError("mouse permission missing")

        def send(kind, xy):
            ev = q.CGEventCreateMouseEvent(None, kind, xy, q.kCGMouseButtonLeft)
            q.CGEventPost(q.kCGHIDEventTap, ev)

        def guard():
            if self.rec.stop.is_set():
                raise RuntimeError("stopped")
            win.guard()

        guard()
        self.rec.log("gesture", start=start, end=end, desktop_start=a, desktop_end=b)
        pos = a
        send(q.kCGEventLeftMouseDown, pos)
        try:
            sleep(0.06)
            if end is not None:
                n = max(1, round(duration * 50))
                began = monotonic()
                for i in range(1, n + 1):
                    guard()
                    pos = tuple(x + (y - x) * i / n for x, y in zip(a, b))
                    send(q.kCGEventLeftMouseDragged, pos)
                    sleep(max(0, began + duration * i / n - monotonic()))
        finally:
            send(q.kCGEventLeftMouseUp, pos)
