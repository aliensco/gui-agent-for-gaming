"""只读路径的传输隔离与字段测试，不读取个人密钥。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from agents.deepseek_client import APIError
from ark.cloud import read_local
from ark.connection import CN
from ark.observe import classify, collect


class FakeCloud:
    def preflight(self):
        pass

    def ask(self, role, system, skill, png, context):
        assert role == "screen" and context == {"task": "scene_recognition"}
        return json.dumps(dict(phase="agreement", evidence=["dialog"], can_deploy=False)), dict(
            model="deepseek-flash",
            prompt_tokens=200,
            completion_tokens=12,
            cost_micro_cny=496,
            elapsed_ms=1,
        )


class ReadOnlyTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.adb = self.root / "adb.exe"
        self.adb.touch()
        self.png = cv2.imencode(".png", np.arange(10000, dtype=np.uint8).reshape((100, 100)))[
            1
        ].tobytes()

    def test_explicit_key_no_logging(self):
        key = "sk-" + "a" * 32
        path = self.root / "sample.txt"
        path.write_text("test = " + key, encoding="utf-16")
        self.assertEqual(read_local(path), key)
        path.write_text(key + " " + key + "X", encoding="utf-8")
        with self.assertRaises(APIError) as error:
            read_local(path)
        self.assertNotIn(key, str(error.exception))

    def test_frame_and_one_readonly_request(self):
        def fake(adb, *args):
            if args[-2:] == ("screencap", "-p"):
                return self.png.replace(b"\n", b"\r\n")
            self.assertEqual(args[-2:], ("dumpsys", "window"))
            return f"mCurrentFocus=Window{{abc u0 {CN}/game}}".encode()

        with (
            patch("ark.observe.local_serials", return_value=["emulator-5554"]),
            patch("ark.observe.command", fake),
        ):
            info = collect(self.root / "read", 2, 0, adb=self.adb)
        self.assertEqual((info["frames"], info["actions"], info["uploaded"]), (2, 0, False))
        result = classify(self.root / "read/capture-00001.png", client=FakeCloud())
        self.assertFalse(result["result"]["can_deploy"])
        self.assertEqual(result["calls"], 1)

    def test_focus_switched_never_save(self):
        ok = f"mCurrentFocus=Window{{abc u0 {CN}/game}}".encode()
        with (
            patch("ark.observe.local_serials", return_value=["emulator-5554"]),
            patch("ark.observe.command", side_effect=[ok, ok, self.png, b"mCurrentFocus=other"]),
        ):
            with self.assertRaises(ValueError):
                collect(self.root / "read", 1, adb=self.adb)
        self.assertFalse(list((self.root / "read").glob("*.png")))
