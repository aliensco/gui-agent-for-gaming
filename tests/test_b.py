import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from environment.capture import DemoCamera
from vision.analyzer import DemoVision


class VisionTests(unittest.TestCase):
    def test_mapping(self):
        b = DemoVision()
        self.assertEqual(b.grid_center("demo-v1", [4, 3]), [360, 280])
        for version, tile in [("old", [0, 0]), ("demo-v1", [6, 4])]:
            with self.assertRaises(ValueError):
                b.grid_center(version, tile)

    def test_read(self):
        with TemporaryDirectory() as tmp:
            camera = DemoCamera()
            camera.marks.append([200, 200])
            camera.deployed.add("芬")
            state = DemoVision().analyze(Path(tmp), camera.capture(Path(tmp), 0))
            self.assertEqual(state["occupied"], [[2, 2]])
            self.assertEqual(state["cards"][0]["name"], "克洛丝")
