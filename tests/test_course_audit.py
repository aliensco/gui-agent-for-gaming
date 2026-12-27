from datetime import UTC, datetime, timedelta
from unittest import TestCase
from unittest.mock import patch

from ark import course_verify as audit
from ark import grid_holdout as grid
from ark import timing_audit as ta


class TestCourseAudit(TestCase):
    def test_interleaving_supplement_is_allowed_but_overlap_is_not(self):
        time = datetime(2026, 12, 27, tzinfo=UTC)
        sec = timedelta(seconds=1)
        periods = [(time + 3 * sec, time + 5 * sec, "official"), (time, time + 2 * sec, "fixed")]
        audit.check_intervals(periods)
        with self.assertRaises(ValueError):
            audit.check_intervals([*periods, (time + sec, time + 4 * sec, "guide")])
        with self.assertRaises(ValueError):
            audit.check_intervals([(time, time, "empty")])

    def test_grid_width_not_constant_and_strict_threshold(self):
        def row(x, y, left, right, cy):
            return dict(x=x, y=y, left=left, right=right, cy=cy, frame_sha256="hash")

        labels = [row(x, y, 150, 250, 175) for x, y in grid.SITES]
        labels[1].update(left=148, right=252)
        labels[9].update(left="NA", right="NA", cy="NA")
        with patch.object(grid.maps, "center", return_value=(200, 200)):
            res = grid.measure(labels, "hash")
            self.assertFalse(res[0]["within"])
            self.assertTrue(res[1]["within"])
            self.assertIsNone(res[9]["error_px"])
            self.assertEqual(sum(r["high"] for r in res), 5)
            with self.assertRaises(ValueError):
                grid.measure(labels, "other")
            with self.assertRaises(ValueError):
                grid.measure(labels[:-1], "hash")

    def test_capture_time_and_pending_swipe_are_separate(self):
        events = []

        def emit(k, t, **values):
            events.append(dict(event=k, t_ms=t, **values))

        image = "003-view.png"
        emit("battle", 20)
        emit("frame", 230, image=image, capture_ms=150)
        emit("observation", 255, image=image)
        emit("decision", 500, image=image, trace=dict(elapsed_ms=224, calls=2))
        emit("dispatch", 720, kind="swipe", reason="place-x", frame="004-pre-drop.png")
        emit("returned", 2360, kind="swipe", reason="place-x")
        emit("dispatch", 3000, kind="swipe", reason="direction-left", frame="005-selector.png")
        emit("returned", 4000, kind="swipe", reason="direction-left")
        emit("receipt", 4900, image="006-feedback.png", ok=False)
        emit("receipt", 5500, image="007-feedback.png", ok=True)
        measured, ok = ta.measure(events)
        self.assertEqual(ok, 1)
        self.assertEqual(len(measured), 9)
        self.assertEqual(
            {e["metric"]: e["ms"] for e in measured},
            dict(
                capture=150,
                vision=25,
                model=224,
                guard=220,
                drag=1640,
                face=1000,
                feedback=900,
                loop=5420,
                first=5480,
            ),
        )

    def test_no_timings_do_not_count_as_zero(self):
        self.assertIsNone(ta.summary([])["p50_ms"])
        self.assertEqual(ta.summary([127])["p95_ms"], 127)
        self.assertEqual(ta.summary([1, 200, 201])["p95_ms"], 200.9)
