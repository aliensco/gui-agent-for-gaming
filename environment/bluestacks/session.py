"""Assembly for A. No network requests, no implicit mouse input."""

from contextlib import closing, contextmanager

from environment.live import LiveCamera, LiveController

from .platform_io import Mouse, window_type
from .recorder import Recorder


@contextmanager
def session(
    log, *, window_id, crop, calib_id, inspect, confirm, max_age_ms, backend="native", armed=False
):
    cls = window_type(backend)
    with closing(cls(window_id, crop)) as win, Recorder(win, log.folder / "capture") as rec:
        rec.log(
            "binding",
            run_id_link=log.run_id,
            offset_ms=round(rec.start * 1000 - log.start / 1e6),
            window_id=window_id,
            crop=crop,
            backend=backend,
            calib_id=calib_id,
        )
        cam = LiveCamera(rec)
        yield (
            cam,
            LiveController(
                cam,
                Mouse(rec),
                calib_id=calib_id,
                inspect=inspect,
                confirm=confirm,
                max_age_ms=max_age_ms,
                armed=armed,
            ),
        )
