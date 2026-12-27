import unittest

import numpy as np

from ark import hud_quality as h


class ScreenshotTest(unittest.TestCase):
    def test_miss_and_error_use_different_counts(self):
        row = {k: 1 for k in h.FIELDS} | {k + "_pred": "1" for k in h.FIELDS}
        row["condition"] = "dim"
        other = dict(row, life_pred="0", kills_pred=None, total_pred="")
        self.assertEqual(
            h.summarize([row, other])["dim"],
            dict(frames=2, correct=7, rejected=2, wrong=1, complete=1),
        )

    def test_reference_does_not_require_a_known_factor(self):
        image = np.zeros((720, 1280, 3), np.uint8)
        image[35:73, 1185:1234] = [153, 200, 204]
        image[100, 600] = [60, 153, 240]
        result, ref = h.white_reference(image)
        self.assertEqual(ref, 153)
        self.assertEqual(result[100, 600].tolist(), [100, 255, 255])
        self.assertEqual(image[100, 600].tolist(), [60, 153, 240])

    def test_dark_region_or_white_pause_does_not_trigger_amplification(self):
        for tone in (0, 127, 245, 255):
            image = np.full((720, 1280, 3), tone, np.uint8)
            self.assertIs(h.white_reference(image)[0], image)
        with self.assertRaises(ValueError):
            h.white_reference(np.zeros((120, 320, 3), np.uint8))

    def test_conditions_have_independent_sources(self):
        image = np.full((720, 1280, 3), 200, np.uint8)
        image[60, 60] = 250
        frames = dict(h.variants(image))
        self.assertEqual(set(frames), set(h.TITLES))
        self.assertEqual(frames["dim"][60, 60, 0], 175)
        self.assertEqual(frames["shift"][63, 66, 0], 250)
        self.assertTrue(all(x.shape == image.shape for x in frames.values()))
        self.assertEqual(image[60, 60, 0], 250)
