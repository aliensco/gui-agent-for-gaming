"""Standalone local tools. No team contracts, model SDK or network service required."""

from contextlib import closing, contextmanager
from pathlib import Path
from threading import RLock
from time import monotonic, sleep

import cv2
import numpy as np

from .platform_io import DEFAULT_CROP, Mouse, choose_window, desktop, window_type
from .recorder import Recorder


class SceneChanged(RuntimeError):
    """New observation required before choosing another action."""


def check_reference(before, now, points):
    if before.shape != now.shape:
        raise SceneChanged("画面尺寸变化")
    if before.std() < 3 or now.std() < 3:
        raise SceneChanged("空白画面")
    diff = cv2.absdiff(before, now)
    if diff.mean() > 12:
        raise SceneChanged("画面已变化")
    h, w = now.shape[:2]
    radius = max(8, h // 30)
    for x, y in points:
        if not (0 <= x < w and 0 <= y < h):
            raise ValueError("坐标越界")
        if diff[max(0, y - radius) : y + radius, max(0, x - radius) : x + radius].mean() > 15:
            raise SceneChanged("目标附近已变化")


def wait_for_feedback(rec, reference):
    """Wait for a visible response and two quiet samples. Never infer tactical success."""

    def thumb(image):
        return cv2.resize(image, (160, 90), interpolation=cv2.INTER_AREA)

    def fraction(a, b):
        return float((cv2.absdiff(a, b).max(axis=2) > 18).mean())

    before = previous = thumb(reference)
    changed = False
    quiet = 0
    began = monotonic()
    # Limit both the number of reads and how long we poll a running battle.
    for index in range(1, 10):
        if rec.stop.is_set():
            raise RuntimeError("stopped")
        sleep(0.10)
        with rec.lock:
            current = thumb(rec.window.grab())
        changed |= fraction(before, current) >= 0.01
        quiet = quiet + 1 if fraction(previous, current) < 0.005 else 0
        previous = current
        if changed and quiet >= 2:
            break
        if monotonic() - began >= 1.15:
            break
    state = "unchanged" if not changed else ("settled" if quiet >= 2 else "moving")
    rec.log(
        "visual_feedback",
        state=state,
        samples=index,
        elapsed_ms=round((monotonic() - began) * 1000),
    )
    return state


class Game:
    """One local gesture per observed frame. Caller supplies trusted screen coordinates."""

    def __init__(self, rec, *, armed=False, max_age_ms=1500):
        if not 0 < max_age_ms <= 60000:
            raise ValueError("invalid observation lifetime")
        self.rec = rec
        self.armed = armed is True
        self.ttl = max_age_ms / 1000
        self.reference = None
        self.pending = None
        self.started = False
        self.lock = RLock()

    def observe(self):
        with self.lock:
            self.pending = None
            began = monotonic()
            frame = self.rec.frame()
            image = cv2.imdecode(
                np.fromfile(self.rec.folder / frame["image"], dtype=np.uint8), cv2.IMREAD_COLOR
            )
            if image is None:
                raise RuntimeError("cannot read observation")
            self.reference = image
            self.pending = (frame["frame_id"], began)
            return frame

    def click(self, frame_id, point):
        return self._act(frame_id, "click", point)

    def start_once(self, frame_id, point):
        """One operator-authorized start button press. Does not select a stage or refill."""
        return self._act(frame_id, "start", point)

    def drag(self, frame_id, start, end, duration_ms=350):
        return self._act(frame_id, "drag", start, end, duration_ms)

    def _act(self, frame_id, kind, start, end=None, duration_ms=350):
        with self.lock:

            def result(status, reason, after=None, feedback=None):
                return self.rec.log(
                    "local_receipt",
                    kind=kind,
                    source_frame=frame_id,
                    after_frame=after,
                    visual_feedback=feedback,
                    status=status,
                    reason=reason,
                )

            if type(frame_id) is not int or not self.pending or self.pending[0] != frame_id:
                return result("rejected", "stale_or_consumed")
            _, timestamp = self.pending
            self.pending = None
            if kind == "start" and self.started:
                return result("rejected", "already_started")
            if self.rec.stop.is_set() or monotonic() - timestamp >= self.ttl:
                return result("rejected", "stopped_or_stale")
            points = [start] if end is None else [start, end]
            if kind == "drag" and end is None:
                return result("rejected", "missing_endpoint")
            if type(duration_ms) is not int or not 100 <= duration_ms <= 1500:
                return result("rejected", "invalid_duration")
            if not all(
                isinstance(p, (list, tuple)) and len(p) == 2 and all(type(x) is int for x in p)
                for p in points
            ):
                return result("rejected", "invalid_coordinates")
            win = self.rec.window
            try:
                mapped = [desktop(win.rect, win.scale, p) for p in points]
                self.rec.log(
                    "local_plan",
                    kind=kind,
                    source_frame=frame_id,
                    points=points,
                    desktop=mapped,
                    duration_ms=duration_ms,
                )
                if not self.armed:
                    return result("preview", "input_disabled")
                check_reference(self.reference, win.grab(), points)
            except SceneChanged as exc:
                return result("rejected", str(exc))
            except RuntimeError as exc:
                # Window/focus failures are terminal. A later focus regain must not rearm input.
                self.rec.stop.set()
                return result("rejected", str(exc))
            except ValueError as exc:
                return result("rejected", str(exc))
            if monotonic() - timestamp >= self.ttl:
                return result("rejected", "expired_during_check")
            if kind == "start":
                self.started = True
            after_id = None
            try:
                Mouse(self.rec).gesture(*points, duration=duration_ms / 1000)
                after_id = self.rec.frame("after")["frame_id"]
                feedback = wait_for_feedback(self.rec, self.reference)
            except Exception as exc:
                self.rec.stop.set()
                return result("unknown", str(exc), after_id)
            return result("unknown", "review_after_frame", after_id, feedback)


@contextmanager
def open_game(
    folder, *, window_id=None, crop=DEFAULT_CROP, backend="native", armed=False, max_age_ms=1500
):
    """Use in foreground. Artifacts are written to a new directory."""
    cls = window_type(backend)
    with closing(cls(choose_window(window_id), crop)) as win, Recorder(win, Path(folder)) as rec:
        yield Game(rec, armed=armed, max_age_ms=max_age_ms)
