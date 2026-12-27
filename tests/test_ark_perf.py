import tempfile
import unittest
from pathlib import Path

from ark.ld9 import PENDING, parse, review, save, summarize


def sample(start, step, frames=90):
    return dict(
        utc="2026-01-01T10:00:00Z",
        vsync_ns=16666666,
        present_ns=[0, PENDING, *(start + i * step for i in range(frames))],
    )


class PresentationTests(unittest.TestCase):
    def test_skip_empty_and_pending(self):
        item = parse(b"16666666\n111 1001 1022\n222 4001 3333\n")
        self.assertEqual(item["present_ns"], [1001, 4001])
        for raw in (b"", b"0\n", b"16666666\n", b"123\n1 2"):
            with self.assertRaises(ValueError):
                parse(raw)

    def test_deduplicate_and_allow_stalled_window(self):
        first = sample(10, 16666666)
        result = summarize([first, first])
        self.assertEqual(result["distinct_timestamps"], 90)
        self.assertIsNone(result["above_30_observed"])
        self.assertEqual(result["windows"][1]["new_timestamps"], 0)

    def test_vsync_different_from_render_rate(self):
        for step in (16666666, 33333333):
            result = summarize([sample(10, step), sample(10 + 32 * step, step)])
            self.assertEqual(result["windows"][0]["vsync_hz"], 60)
            self.assertEqual(result["distinct_timestamps"], 122)
            self.assertEqual(result["above_30_observed"], step == 16666666)

    def test_review_detects_modified_summary(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            save(path / "sample-0.json", sample(1, 16666666))
            self.assertEqual(review(path)["windows"][0]["buffer_fps"], 60)
            save(path / "summary.json", {})
            with self.assertRaises(ValueError):
                review(path)
