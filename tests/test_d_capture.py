"""本地传输测试，不需安卓或云调用。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import cv2
import numpy as np

from evolution import d_capture as cap
from evolution import d_capture_bench as bench


class CaptureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bgr = np.zeros((720, 1280, 3), np.uint8)
        cls.bgr[::6, ::3] = [17, 131, 229]
        cls.raw = (
            cap.HEADER.pack(1280, 720, 1, 1) + cv2.cvtColor(cls.bgr, cv2.COLOR_BGR2RGBA).tobytes()
        )

    def test_full_image_and_channel_order(self):
        self.assertTrue(np.array_equal(cap.decode_raw(self.raw), self.bgr))

    def test_reject_partial_oversized_wrong_format_and_black(self):
        for bad in (
            self.raw[:-1],
            self.raw + b"!",
            cap.HEADER.pack(720, 1280, 1, 1) + self.raw[16:],
            cap.HEADER.pack(1280, 720, 5, 1) + self.raw[16:],
            self.raw[:16] + bytes(cap.SIZE - 16),
        ):
            with self.assertRaises(ValueError):
                cap.decode_raw(bad)

    def test_shared_name_is_single_use_and_cleared_even_on_error(self):
        with TemporaryDirectory() as temp:
            names = []

            def write(cmd):
                (file,) = Path(temp).iterdir()
                names.append(file.name)
                self.assertEqual(cmd.count(cap.ANDROID + "/" + file.name), 2)
                self.assertEqual(file.stat().st_size, 0)
                file.write_bytes(self.raw if len(names) == 1 else self.raw[:100])
                return "complete\n"

            device = Mock()
            device.shell.side_effect = write
            self.assertTrue(np.array_equal(cap.shared_frame(device, temp), self.bgr))
            with self.assertRaises(cap.BrokenFrame):
                cap.shared_frame(device, temp)
            self.assertNotEqual(*names)
            self.assertFalse(list(Path(temp).iterdir()))

    def test_fallback_checks_focus_and_reads_new_screen(self):
        trial = Mock()
        trial.device.exec_out.side_effect = [
            self.raw[:20],
            cv2.imencode(".png", self.bgr)[1].tobytes(),
        ]
        reader = cap.Capture(trial)
        reader.mode = "shared"
        with patch.object(cap, "shared_frame", side_effect=OSError):
            self.assertTrue(np.array_equal(reader.read("probe"), self.bgr))
        self.assertEqual(trial.check.call_count, 2)
        self.assertEqual(reader.mode, "png")

    def test_stop_during_fallback(self):
        trial = Mock()
        reader = cap.Capture(trial)
        reader.mode = "shared"
        trial.check.side_effect = ValueError("停止")
        with (
            patch.object(cap, "shared_frame", side_effect=cap.BrokenFrame),
            self.assertRaisesRegex(ValueError, "停止"),
        ):
            reader.read("probe")
        trial.device.exec_out.assert_not_called()

    def test_png_fallback_rejects_changed_resolution(self):
        device = Mock()
        device.exec_out.return_value = cv2.imencode(".png", self.bgr[:300])[1].tobytes()
        with self.assertRaises(cap.BrokenFrame):
            cap.capture(device, "png")

    def test_stop_when_foreground_changes(self):
        device = Mock()
        device.shell.side_effect = [" u0 " + bench.FOCUS + "}", " u0 other}"]
        with (
            patch.object(bench, "connect", return_value=device),
            patch.object(bench, "STOP", Mock(exists=Mock(return_value=False))),
            patch.object(bench, "capture", return_value=self.bgr) as capture,
            self.assertRaisesRegex(ValueError, "前台"),
        ):
            bench.bench("2-5")
        device.close.assert_called_once()
        capture.assert_called_once_with(device, "png")

    def test_no_more_reads_outside_practice(self):
        device = Mock()
        device.shell.return_value = " u0 " + bench.FOCUS + "}"
        with (
            patch.object(bench, "connect", return_value=device),
            patch.object(bench, "STOP", Mock(exists=Mock(return_value=False))),
            patch.object(bench, "capture", return_value=self.bgr) as capture,
            patch.object(bench.round2, "practice", return_value=False),
        ):
            self.assertEqual(bench.bench("2-5"), [])
        capture.assert_called_once_with(device, "png")
        device.close.assert_called_once()

    def test_anonymous_measurements(self):
        result = bench.summary()
        self.assertEqual([result[m]["ms"]["n"] for m in ("png", "raw", "shared")], [30, 30, 30])
        self.assertEqual(result["shared"]["ms"]["median"], 48)
        self.assertEqual(result["practice_shared_ms"]["n"], 814)
        self.assertEqual(result["practice_shared_ms"]["under100"], 784)
