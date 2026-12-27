import unittest
from string import digits

import cv2
import numpy as np

from vision.ocr import DigitReader


def render(text, font=cv2.FONT_HERSHEY_SIMPLEX, size=1.0, stroke=2):
    image = np.full((40, 35 * len(text) + 10), 25, np.uint8)
    cv2.putText(image, text, (6, 32), font, size, 240, stroke, cv2.LINE_AA)
    return image


class OCRTests(unittest.TestCase):
    def setUp(self):
        self.reader = DigitReader()

    def test_single_zero_multi_digit_and_range(self):
        for value in [*range(10), 10, 18, 37, 99, 123]:
            with self.subTest(value=value):
                result, score = self.reader.read(render(str(value)), maximum=999)
                self.assertEqual(value, result)
                self.assertGreaterEqual(score, self.reader.threshold)
                self.assertLessEqual(score, 1)
        self.assertIsNone(self.reader.read(render("123"))[0])
        self.assertIsNone(self.reader.read(render("30"), maximum=29)[0])

    def test_antialiasing_bgr_and_mild_noise(self):
        gray = render("28", cv2.FONT_HERSHEY_DUPLEX, 1.2)
        image = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        noise = np.random.default_rng(42).normal(0, 5, image.shape)
        noisy = np.clip(image + noise, 0, 255).astype(np.uint8)
        noisy[3, 5] = 255
        self.assertEqual(self.reader.read(noisy)[0], 28)

    def test_no_partial_or_invented_reading(self):
        for image in (
            np.empty((0, 0), np.uint8),
            np.zeros((40, 72), np.uint8),
            np.full((40, 72), 255, np.uint8),
            render("18")[:, 14:],  # 首位被截断
            render("18")[17:, :],
            render("1?"),
            render("3/9"),
        ):
            self.assertIsNone(self.reader.read(image, maximum=999)[0])

    def test_custom_samples_and_ambiguous_classes(self):
        samples = {d: [render(d), render(d, size=1.2)] for d in digits}
        custom = DigitReader(samples)
        self.assertEqual(custom.read(render("37", size=1.2))[0], 37)
        samples["8"].append(render("9"))
        self.assertIsNone(DigitReader(samples).read(render("9"))[0])

    def test_invalid_configuration(self):
        samples = {d: [render(d)] for d in digits}
        for overrides in ({"4": []}, {"1": [render("12")]}, {"X": [render("0")]}):
            with self.assertRaises(ValueError):
                DigitReader({**samples, **overrides})
        for kw in ({"threshold": 1.1}, {"margin": -0.01}):
            with self.assertRaises(ValueError):
                DigitReader(**kw)
        with self.assertRaises(ValueError):
            self.reader.read(render("1").astype(np.float32))
        with self.assertRaises(ValueError):
            self.reader.read(render("1"), maximum=-1)
