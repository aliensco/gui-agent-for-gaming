"""纯模拟的 Windows 子窗口和 ADB 流。只在临时目录生成测试用 AVI。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from ark import device

PACKAGE = "com.hypergryph.arknights"
SERIAL = "emulator-5554"
WIDTH, HEIGHT = 320, 180


def encode(img):
    return cv2.imencode(".png", img)[1].tobytes()


class FakeWindow:
    def __init__(self):
        self.pixels = np.random.default_rng(6738).integers(32, 220, (HEIGHT, WIDTH, 3), np.uint8)
        self.actions = []
        self.visible = True
        self.stop = False

    def bind(self, hwnd):
        return dict(
            hwnd=hwnd,
            root_hwnd=42,
            pid=321,
            dpi=120,
            x=-400,
            y=70,
            width=WIDTH * 2,
            height=HEIGHT * 2,
            foreground=True,
        )

    def guard(self):
        if not self.visible:
            raise device.DeviceError("遮挡")

    def image(self):
        return self.pixels

    def render(self):
        return self.pixels.copy()

    def send(self, phase, point):
        self.actions.append((phase, point))

    def stopped(self):
        return self.stop


class FakeDevice(device.Device):
    def _run(self, *args):
        if args == ("shell", "dumpsys", "window"):
            return self.window_info.encode()
        if args == ("exec-out", "screencap", "-p"):
            return self.png
        if args == ("shell", "getprop", "ro.product.model"):
            return b"Mock"
        if args == ("shell", "dumpsys", "package", PACKAGE):
            return b"    versionName=mock-version"
        if args == ("shell", "getprop", "ro.build.version.release"):
            return b"Mock"
        if args == ("shell", "wm", "density"):
            return b"Physical density: 420"
        raise AssertionError(args)


class DeviceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="模拟-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.win = FakeWindow()
        self.enterContext(patch.object(device, "_Win", return_value=self.win))
        self.args = ["test.exe", SERIAL, PACKAGE, 12, (WIDTH, HEIGHT), self.root]
        self.dev = FakeDevice(*self.args)
        self.dev.window_info = "mCurrentFocus=Window{42 u0 " + PACKAGE + "/.Game}"
        self.dev.png = encode(self.win.pixels)

    def logs(self, name):
        return [json.loads(x) for x in (self.root / name).read_text(encoding="utf8").splitlines()]

    def test_reject_other_serial_app_window_and_size(self):
        for i, value in (
            (1, "192.168.0.2:5555"),
            (1, "emulator-0"),
            (1, "127.0.0.1:5555 abc"),
            (2, "com.android.settings"),
            (3, 0),
            (4, [900, 1600]),
            (4, [1281, 721]),
        ):
            args = self.args.copy()
            args[i] = value
            with self.assertRaises(ValueError):
                FakeDevice(*args)

    def test_wrong_focus_system_and_multiple_focus_fail_closed(self):
        for report in (
            "",
            self.dev.window_info + "\nmInputShown=true",
            "mCurrentFocus=Window{42 u0 com.hypergryph.arknights.other/.Game}",
            self.dev.window_info + "\n" + self.dev.window_info,
        ):
            self.dev = FakeDevice(*self.args)
            self.dev.window_info = report
            with self.assertRaises(device.DeviceError), self.dev:
                self.fail("错误的目标不应进入会话")
        self.assertEqual(self.win.actions, [])

    def test_read_only_does_not_allow_input(self):
        with self.dev as d:
            self.assertEqual(d.capture(), self.dev.png)
            with self.assertRaises(device.DeviceError):
                d.tap((1, 1))
        self.assertFalse((self.root / "run.avi").exists())
        with self.assertRaises(FileExistsError), FakeDevice(*self.args):
            self.fail("不应覆盖同一局号")
        self.assertEqual(self.win.actions, [])

    def test_legacy_adb_crlf_and_cached_transport(self):
        class Old(FakeDevice):
            attempts = 0

            def _run(self, *args):
                if args == ("exec-out", "screencap", "-p"):
                    self.attempts += 1
                    raise device.DeviceError("1.0.31")
                if args == ("shell", "screencap", "-p"):
                    return self.png.replace(b"\n", b"\r\n")
                return super()._run(*args)

        older = Old(*self.args)
        older.png = self.dev.png
        older.window_info = self.dev.window_info
        with older as d:
            self.assertEqual(d.capture(), older.png)
            self.assertEqual(d.capture(), older.png)
            self.assertEqual(d._transport, "shell")
        self.assertEqual(older.attempts, 1)

    def test_legacy_without_crlf_keeps_png_intact(self):
        with patch.object(self.dev, "_run", side_effect=[b"unknown command", self.dev.png]):
            self.assertEqual(self.dev._png(), self.dev.png)

    def test_no_render_api_uses_adb_for_video(self):
        with patch.object(self.win, "render", side_effect=TypeError("unsupported window")):
            with self.dev as d:
                d.record()
                self.assertEqual(d._mode, "adb")
                d.capture()
        rows = self.logs("video.jsonl")
        self.assertTrue(rows)
        self.assertTrue(all(row["source"] == "adb" for row in rows))

    def test_black_wrong_size_and_wrong_device_pixels(self):
        for data in (
            b"fake",
            encode(np.zeros((HEIGHT, WIDTH, 3), np.uint8)),
            encode(self.win.pixels[1:]),
        ):
            with self.assertRaises(device.DeviceError):
                device._image(data, (WIDTH, HEIGHT))
        with self.dev as d:
            self.win.pixels[:] = self.win.pixels // 3
            with self.assertRaisesRegex(device.DeviceError, "不一致"):
                d.capture()

    def test_transition_records_black_without_using_black_as_observation(self):
        with patch.object(self.win, "render", side_effect=TypeError("no api")):
            with self.dev as d:
                with self.assertRaises(device.DeviceError):
                    d.loading(20)
                d.record()
                d.capture()
                d.tap((20, 10))
                d.loading(20)
                with self.assertRaises(device.DeviceError):
                    d.loading(20)
                saved = d.png
                d.png = encode(np.zeros_like(self.win.pixels))
                self.assertIsNone(d._read()[0])
                with self.assertRaises(device.DeviceError):
                    d.tap((20, 10))
                d.png = saved
                self.assertEqual(d.capture(), saved)
        self.assertTrue(any(row["transition"] for row in self.logs("video.jsonl")))
        self.assertEqual([a for a, _ in self.win.actions], ["down", "up"])

    def test_black_outside_transition_is_fatal(self):
        with self.dev as d:
            d.png = encode(np.zeros_like(self.win.pixels))
            with self.assertRaisesRegex(device.DeviceError, "黑屏"):
                d.capture()
            with self.assertRaises(InterruptedError):
                d.check_stop()

    def test_transition_rejects_mismatch_and_never_uses_it_as_evidence(self):
        with self.dev as d:
            d.record()
            d.capture()
            d.tap((20, 10))
            d.loading()
            actual = d.png
            d.png = encode(self.win.pixels // 3)
            self.assertIsNone(d._read()[0])
            with self.assertRaises(device.DeviceError):
                d.tap((50, 20))
            d.png = actual
            self.assertEqual(d.capture(), actual)
        self.assertEqual([p for p, _ in self.win.actions], ["down", "up"])

    def test_stop_keyboard_and_flag(self):
        with self.dev as d:
            self.win.stop = True
            with self.assertRaises(InterruptedError):
                d.capture()
            self.win.stop = False
            with self.assertRaises(InterruptedError):
                d.check_stop()
        (self.root / "STOP").touch()
        other = FakeDevice(*self.args[:-1], self.root / "other")
        other.root.mkdir()
        (other.root / "STOP").touch()
        with self.assertRaises(InterruptedError), other:
            self.fail("有 STOP 文件时不能进入设备")

    def test_resize_or_focus_change_before_sample(self):
        with self.dev as d:
            self.win.visible = False
            with self.assertRaisesRegex(device.DeviceError, "遮挡"):
                d.capture()
        self.assertEqual(self.win.actions, [])

    def test_two_drags_fresh_before_each_and_actual_video(self):
        with self.dev as d:
            d.record()
            d.capture()
            d.drag((100, 150), (200, 100), lambda png: png == d.png)
            with self.assertRaises(device.DeviceError):
                d.drag((200, 100), (220, 100), lambda png: True)
            d.capture()
            d.drag((200, 100), (220, 100), lambda png: png == d.png)
        phases = [p for p, _ in self.win.actions]
        self.assertEqual(phases, (["down"] + ["move"] * 14 + ["up"]) * 2)
        rows = self.logs("pointer.jsonl")
        self.assertEqual([r["gesture"] for r in rows if r["phase"] == "verify"], [1, 2])
        self.assertEqual(rows[0]["render"], [200, 301])
        self.assertEqual(rows[0]["screen"], [-200, 371])
        samples = self.logs("video.jsonl")
        stats = json.loads((self.root / "video_summary.json").read_text(encoding="utf8"))
        self.assertTrue(stats["checked_endpoints"])
        self.assertEqual(stats["samples"], len(samples))
        self.assertGreaterEqual(len(samples), 5)
        self.assertTrue(any(row["source"] == "win32" for row in samples))
        self.assertEqual(
            [row["video_frame"] for row in samples if row["inserted"]],
            sorted({row["video_frame"] for row in samples}),
        )
        cap = cv2.VideoCapture(str(self.root / "run.avi"))
        try:
            self.assertTrue(cap.isOpened())
            self.assertTrue(cap.read()[0])
            self.assertEqual(int(cap.get(cv2.CAP_PROP_FPS)), device.FPS)
            self.assertEqual(int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), samples[-1]["video_frame"] + 1)
        finally:
            cap.release()

    def test_stale_bounds_and_missing_post_tap_observation(self):
        with self.dev as d:
            d.record()
            d.capture()
            for point in [(WIDTH, 0), (0, -1), (0.0, 20)]:
                with self.assertRaises(ValueError):
                    d.tap(point)
            d._observed -= 1600
            with self.assertRaisesRegex(device.DeviceError, "过期"):
                d.tap((0, 0))
            d.capture()
            d.tap((WIDTH - 1, HEIGHT - 1))
            with self.assertRaises(device.DeviceError):
                d.tap((WIDTH - 1, HEIGHT - 1))
        self.assertEqual(self.win.actions, [("down", (639, 359)), ("up", (639, 359))])

    def test_mid_gesture_check_failure_cancel_not_up(self):
        with self.dev as d:
            d.record()
            d.capture()
            with self.assertRaisesRegex(device.DeviceError, "松手"):
                d.drag((10, 20), (100, 80), lambda png: False)
            with self.assertRaises(InterruptedError):
                d.capture()
        self.assertEqual(self.win.actions[-1], ("cancel", (0, 0)))
        self.assertNotIn("up", [p for p, _ in self.win.actions])
        self.assertFalse(self.logs("pointer.jsonl")[-2]["accepted"])

    def test_rapid_stop_during_drag(self):
        def stop(png):
            (self.root / "STOP").touch()
            return True

        with self.dev as d:
            d.record()
            d.capture()
            with self.assertRaises(InterruptedError):
                d.drag((5, 10), (80, 80), stop)
        self.assertEqual(self.win.actions[-1][0], "cancel")
        self.assertNotIn("up", [p for p, _ in self.win.actions])
