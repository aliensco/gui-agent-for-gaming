import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np

from ark.pilot import digest
from ark.transfer import Transfer
from evolution.d_sampling import sampling


class TestSampling(unittest.TestCase):
    def test_scoped_lossless(self):
        t, other = Transfer.__new__(Transfer), Transfer.__new__(Transfer)
        im = np.random.default_rng(3).integers(256, size=(47, 63, 3), dtype=np.uint8)
        t.number = 7
        t.fresh = time.monotonic()
        with TemporaryDirectory() as folder, patch.object(t, "log") as event:
            t.root = Path(folder)
            with sampling(t):
                self.assertEqual((t.sample_interval, other.sample_interval), (0.035, 0.36))
                t.save_frame(im, "view")
                data = t.latest.read_bytes()
                self.assertEqual(event.call_args.kwargs["sha256"], digest(data))
                self.assertEqual(t.latest.name, "008-view.png")
                np.testing.assert_array_equal(cv2.imdecode(np.frombuffer(data, np.uint8), 1), im)
        self.assertEqual(t.sample_interval, 0.36)
        self.assertIs(t.save_frame.__func__, Transfer.save_frame)

    def test_only_active_polling_changes_in_existing_loop(self):
        from ark import edge_face, round2
        from evolution.d_camera import calibrate
        from evolution.d_placement import extended_selectors

        trial = Transfer.__new__(Transfer)
        trial.stage = "2-5"
        original = edge_face.edge_face
        with (
            patch.object(trial, "start_once"),
            patch("ark.transfer.time.sleep", side_effect=RuntimeError("结束单次检查")) as sleep,
        ):

            def check(active, expected):
                trial.started = time.monotonic()
                trial.autoplay = active
                with self.assertRaisesRegex(RuntimeError, "结束单次检查"):
                    trial.run()
                sleep.assert_called_once_with(expected)
                sleep.reset_mock()

            check(True, 0.36)
            with calibrate(trial, round2), extended_selectors(), sampling(trial):
                self.assertIsNot(edge_face.edge_face, original)
                check(True, 0.035)
                check(False, 0.72)
            check(True, 0.36)
            self.assertIs(edge_face.edge_face, original)
            self.assertIs(trial.deploy.__func__, Transfer.deploy)

    def test_independent_options_and_exit(self):
        t = Transfer.__new__(Transfer)
        with self.assertRaises(RuntimeError), sampling(t, rle=False):
            self.assertIs(t.save_frame.__func__, Transfer.save_frame)
            raise RuntimeError
        self.assertEqual(t.sample_interval, 0.36)
        with self.assertRaises(ValueError), sampling(t, interval=0):
            self.fail()
