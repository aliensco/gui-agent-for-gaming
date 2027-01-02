import unittest

import numpy as np

from ark.gate_motion import before_loss, entering, prompt


class TestMotion(unittest.TestCase):
    def test_requires_consecutive_frames(self):
        def frame(t, life=2):
            return [
                dict(event="frame", t_ms=t, image=f"{t}-view.png"),
                dict(event="view", hud=dict(life=life, kills=2, total=50)),
            ]

        pair = frame(100) + frame(310)
        self.assertEqual(before_loss(pair + frame(550, 1)), pair[::2])
        self.assertIsNone(before_loss(pair))
        self.assertIsNone(before_loss(pair + frame(2000, 1)))
        self.assertIsNone(
            before_loss(pair + [dict(event="frame", image="5-held.png")] + frame(550, 1))
        )

    def test_gate_ambiguity_and_direction(self):
        lanes = {(4, 1): [(3, 1), (2, 1)], (4, 2): [(3, 2), (2, 2)]}

        def center(t):
            return t[0] * 85, t[1] * 85

        rng = np.random.default_rng(23)
        bg = rng.integers(0, 90, size=(300, 420), dtype=np.uint8)
        pattern = rng.integers(0, 256, size=(42, 48), dtype=np.uint8)

        def image(x, both=False):
            im = bg.copy()
            for y in [85, 170] if both else [170]:
                im[y - 30 : y + 12, x : x + 48] = pattern
            return im

        def read(a, b):
            return entering(a, b, lanes, center)

        a, b = image(204), image(248)
        self.assertEqual(read(a, b)["door"], [4, 2])
        self.assertIsNone(read(a, a))
        self.assertIsNone(read(b, a))
        self.assertIsNone(read(image(204, True), image(248, True)))
        self.assertIsNone(read(a, np.roll(a, 26, axis=1)))
        self.assertEqual(prompt(None), "")
