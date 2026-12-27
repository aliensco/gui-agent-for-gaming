import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2

from extras.emulator.adapter import Emulator, record, review
from vision.fixtures import generate
from vision.images import read_image


class Replay:
    def __init__(self, base, sequence):
        self.base = base
        self.sequence = iter(sequence)

    def metadata(self):
        return {"model": "fixture", "density": "test"}

    def read(self):
        image = read_image(self.base, f"holdout/{next(self.sequence)}.png")
        padded = cv2.copyMakeBorder(image, 7, 9, 10, 6, cv2.BORDER_CONSTANT, value=(12, 15, 28))
        return cv2.imencode(".png", padded)[1].tobytes()


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.base = cls.root / "source"
        generate(cls.base)
        cls.profile = cls.base / "profile.json"

    def run_capture(self, seq, **kwargs):
        self.out = self.root / self._testMethodName
        return record(
            Replay(self.base, seq),
            self.profile,
            self.out,
            kwargs.get("size", [976, 556]),
            [10, 7, 960, 540],
            [[0, 0, 2, 2]],
            len(seq),
            0,
        )

    def test_two_segments(self):
        self.assertEqual(
            self.run_capture(["01", "drag", "direction", "02", "win", "03"]), "settlement"
        )
        self.assertEqual(len((self.out / "frames.jsonl").read_text().splitlines()), 5)
        first = read_image(self.out, "frames/0001.png")
        self.assertEqual(first.shape, (540, 960, 3))
        self.assertFalse(first[:2, :2].any())

        def check(direction="right"):
            return review(self.profile, self.out, [1, 2, 3, 4], "岩", [2, 2], direction, 60)

        result = check()
        self.assertEqual(result["receipt"]["status"], "ok")
        self.assertEqual(result["expected_device_segments"][0][0], [127, 479])
        start, end = result["expected_device_segments"][1]
        self.assertEqual(end, [start[0] + 60, start[1]])
        self.assertEqual(check("left")["receipt"]["status"], "unknown")
        (self.out / "frames/0003.png").write_bytes(b"bad")
        with self.assertRaises(ValueError):
            check()

    def test_no_cost(self):
        self.run_capture(["17", "drag", "direction", "02"])
        with self.assertRaisesRegex(ValueError, "费用"):
            review(self.profile, self.out, [1, 2, 3, 4], "岩", [2, 2], "right", 60)

    def test_window_changed(self):
        emulator = Emulator("127.0.0.1:62001", "test.demo")
        with patch.object(
            emulator,
            "_read",
            side_effect=[
                b"mCurrentFocus=Window{f u0 test.demo/.A}",
                b"png",
                b"mCurrentFocus=Window{f u0 test.demo/.B}",
            ],
        ):
            with self.assertRaises(RuntimeError):
                emulator.read()
        with patch.object(
            emulator, "_read", return_value=b"mCurrentFocus=Window{f u0 test.demo.other/.A}"
        ) as mock:
            with self.assertRaises(RuntimeError):
                emulator.read()
            self.assertEqual(mock.call_count, 1)

    def test_invalid_serial_and_synthetic(self):
        for addr in ["192.0.2.1:1234", "other", "127.0.0.1:78912", "emulator-1234 more"]:
            with self.assertRaises(ValueError):
                Emulator(addr, "test.demo")
        with patch("subprocess.run") as mock:
            with self.assertRaisesRegex(ValueError, "实机标定"):
                record(
                    Emulator("emulator-5554", "test.demo"),
                    self.profile,
                    self.root / "never",
                    [960, 540],
                    [0, 0, 960, 540],
                    [],
                )
            mock.assert_not_called()

    def test_stop(self):
        def stop():
            (self.out / "STOP").touch()
            return dict(model="fixture", density="test")

        with patch.object(Replay, "metadata", side_effect=stop):
            self.assertEqual(self.run_capture(["01"]), "stopped")
        self.assertFalse(list(self.out.rglob("*.png")))

    def test_dimension_changed(self):
        with self.assertRaisesRegex(ValueError, "尺寸"):
            self.run_capture(["01"], size=[980, 556])
        self.assertFalse(list(self.out.rglob("*.png")))

    def test_camera_shift(self):
        with patch.object(
            Replay,
            "read",
            return_value=cv2.imencode(".png", cv2.flip(read_image(self.base, "holdout/01.png"), 0))[
                1
            ].tobytes(),
        ):
            with self.assertRaises(RuntimeError):
                record(
                    Replay(self.base, []),
                    self.profile,
                    self.root / "drift",
                    [960, 540],
                    [0, 0, 960, 540],
                    [],
                )
            self.assertFalse(list((self.root / "drift").rglob("*.png")))

    def test_bad_mask_before_connection(self):
        with (
            patch.object(Replay, "metadata") as metadata,
            self.assertRaisesRegex(ValueError, "越界"),
        ):
            record(
                Replay(self.base, []),
                self.profile,
                self.root / "mask",
                [960, 540],
                [0, 0, 960, 540],
                [[958, 0, 12, 12]],
            )
        metadata.assert_not_called()

    def test_read_only_transport(self):
        emulator = Emulator("emulator-5554", "test.demo")
        focus = b"mCurrentFocus=Window{f u0 test.demo/.A}"
        with patch("subprocess.run") as run:
            outputs = [b"Emulator", b"Physical density: 420", focus, b"png", focus]
            from types import SimpleNamespace

            run.side_effect = [SimpleNamespace(stdout=item) for item in outputs]
            self.assertEqual(emulator.metadata()["density"], "Physical density: 420")
            self.assertEqual(emulator.read(), b"png")
        prefix = ["adb", "-H", "127.0.0.1", "-P", "5037", "-s", "emulator-5554"]
        allowed = [
            ["shell", "getprop", "ro.product.model"],
            ["shell", "wm", "density"],
            ["shell", "dumpsys", "window"],
            ["exec-out", "screencap", "-p"],
            ["shell", "dumpsys", "window"],
        ]
        self.assertEqual(
            [item.args[0] for item in run.call_args_list], [prefix + c for c in allowed]
        )
