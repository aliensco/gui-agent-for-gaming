"""雷电 9.1 兼容性回归。只使用伪造的 ADB 输出和窗口属性。"""

import subprocess
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from ark import connection
from ark.connection import BILI, CN
from ark.device import DeviceError, _Win


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(connection, "adb_path", return_value="fake-adb"))
        self.enterContext(patch.object(connection, "discover_windows", return_value=[]))
        self.enterContext(patch.object(connection, "read_key", side_effect=connection.APIError()))
        self.enterContext(patch.object(connection, "command", side_effect=self.reply))
        self.query = ("pm", "list", "packages", CN)
        self.calls = []
        self.answers = {
            self.query: f"package:{CN}\r\n",
            ("dumpsys", "package", CN): "  versionName=1.2.3",
            ("dumpsys", "window", "windows"): f"mCurrentFocus=Window{{abc u0 {CN}/.Game}}",
            ("wm", "size"): "Physical size: 1280x720",
            ("wm", "density"): "Physical density: 240",
            ("getprop", "ro.build.version.release"): "9",
            ("getprop", "ro.product.cpu.abilist"): "x86_64,x86",
        }

    def reply(self, adb, *args):
        self.assertEqual(adb, "fake-adb")
        if args == ("devices",):
            return b"List of devices attached\nemulator-5554\tdevice\n"
        self.assertEqual(args[:3], ("-s", "emulator-5554", "shell"))
        command = args[3:]
        self.calls.append(command)
        answer = self.answers[command]  # 未登记的查询、截图和操作直接失败。
        if isinstance(answer, Exception):
            raise answer
        return answer.encode()

    def test_only_official_client_does_not_query_absent_channel(self):
        result = connection.diagnostic()
        self.assertEqual(result["installed"], {CN: "1.2.3"})
        self.assertEqual(result["active"], CN)
        self.assertEqual(self.calls.count(self.query), 1)
        self.assertNotIn(("dumpsys", "package", BILI), self.calls)

    def test_similar_names_never_match_either_channel(self):
        self.answers[self.query] = f"package:{CN}.test\r\npackage:other.{CN}\r\npackage:{BILI}2\r\n"
        result = connection.diagnostic()
        self.assertEqual(result["installed"], {})
        self.assertIsNone(result["active"])
        self.assertFalse(any(args[:2] == ("dumpsys", "package") for args in self.calls))

    def test_bilibili_does_not_imply_official_client(self):
        self.answers[self.query] = f"package:{BILI}\npackage:{CN}.test"
        self.answers["dumpsys", "package", BILI] = "versionName=4.5.6"
        self.answers["dumpsys", "window", "windows"] = f"mCurrentFocus=Window{{x u0 {BILI}/.Game}}"
        result = connection.diagnostic()
        self.assertEqual(result["installed"], {BILI: "4.5.6"})
        self.assertEqual(result["active"], BILI)
        self.assertNotIn(("dumpsys", "package", CN), self.calls)

    def test_package_listing_and_version_errors_propagate(self):
        for command in (self.query, ("dumpsys", "package", CN)):
            failure = subprocess.CalledProcessError(1, command)
            with self.subTest(command=command), patch.dict(self.answers, {command: failure}):
                with self.assertRaises(subprocess.CalledProcessError) as caught:
                    connection.diagnostic()
                self.assertIs(caught.exception, failure)


class MappingLayerTests(unittest.TestCase):
    def setUp(self):
        # 跳过 Win32 初始化，既不加载系统 DLL，也不枚举或读取真实窗口。
        win = self.win = object.__new__(_Win)
        win.info = dict(
            hwnd=21, root_hwnd=20, pid=300, x=-70, y=46, width=1280, height=720, dpi=120
        )
        self.layer = dict(win.info, hwnd=40, root_hwnd=40)
        win.ui = Mock()
        win.ui.GetAncestor.return_value = win.info["root_hwnd"]
        win.ui.WindowFromPoint.return_value = self.layer["hwnd"]
        win.ui.IsChild.return_value = False
        win.physical = nullcontext
        win.text = Mock(return_value="LDPlayerMotionMappingFrame")
        win.pid = Mock(return_value=win.info["pid"])
        win.describe = {21: win.info, 40: self.layer}.__getitem__

    def test_matching_overlay_is_accepted_by_guard(self):
        self.assertTrue(self.win._mapping_layer(40))
        self.win.text.assert_called_once_with(40, True)
        self.win.ui.GetAncestor.assert_called_once_with(40, 3)  # GA_ROOTOWNER
        self.win.guard()
        self.win.guard((640, 360))

    def test_missing_handle_wrong_class_pid_or_owner_are_refused(self):
        self.assertFalse(self.win._mapping_layer(None))
        for api, value in (
            (self.win.text, "LDPlayerMotionMappingFrameExtra"),
            (self.win.pid, 301),
            (self.win.ui.GetAncestor, 22),
        ):
            with self.subTest(value=value), patch.object(api, "return_value", value):
                self.assertFalse(self.win._mapping_layer(40))
                with self.assertRaisesRegex(DeviceError, "遮挡"):
                    self.win.guard((100, 100))

    def test_mismatch_in_second_pid_check_geometry_or_dpi_is_refused(self):
        for field in ("pid", "x", "y", "width", "height", "dpi"):
            with self.subTest(field=field), patch.dict(self.layer, {field: self.layer[field] + 1}):
                self.assertFalse(self.win._mapping_layer(40))
                with self.assertRaisesRegex(DeviceError, "遮挡"):
                    self.win.guard()
