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

    def test_independent_options_and_exit(self):
        t = Transfer.__new__(Transfer)
        with self.assertRaises(RuntimeError), sampling(t, rle=False):
            self.assertIs(t.save_frame.__func__, Transfer.save_frame)
            raise RuntimeError
        self.assertEqual(t.sample_interval, 0.36)
        with self.assertRaises(ValueError), sampling(t, interval=0):
            self.fail()
