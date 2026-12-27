"""指定雷电渲染子窗口接收鼠标消息，指定本地 Android 设备提供原始战场像素。"""

import ctypes as c
import hashlib
import json
import os
import re
import subprocess
import threading
import time
from contextlib import contextmanager
from ctypes import wintypes as w
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import ImageGrab

_PACKAGES = {"com.hypergryph.arknights", "com.hypergryph.arknights.bilibili"}
_MOUSE = {"down": 0x201, "move": 0x200, "up": 0x202, "cancel": 0x01F}
FPS = 10


class DeviceError(RuntimeError):
    """输入链路出现不确定性，停止本局，原地保留证据。"""


class _Win:
    """显式声明指针宽度。每条采集线程独立使用物理像素坐标。"""

    def __init__(self):
        if os.name != "nt":
            raise DeviceError("雷电窗口驱动仅支持 Windows")
        self.ui = c.WinDLL("user32", use_last_error=True)
        self.kernel = c.WinDLL("kernel32", use_last_error=True)
        ui, k = self.ui, self.kernel
        ptr = c.c_void_p
        self.callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

        def declare(fn, output, *args):
            fn.restype = output
            fn.argtypes = args

        declare(ui.EnumWindows, w.BOOL, self.callback, w.LPARAM)
        declare(ui.EnumChildWindows, w.BOOL, w.HWND, self.callback, w.LPARAM)
        declare(ui.SetThreadDpiAwarenessContext, ptr, ptr)
        declare(ui.GetWindowThreadProcessId, w.DWORD, w.HWND, c.POINTER(w.DWORD))
        declare(ui.GetClassNameW, c.c_int, w.HWND, w.LPWSTR, c.c_int)
        declare(ui.GetWindowTextW, c.c_int, w.HWND, w.LPWSTR, c.c_int)
        declare(ui.GetClientRect, w.BOOL, w.HWND, c.POINTER(w.RECT))
        declare(ui.ClientToScreen, w.BOOL, w.HWND, c.POINTER(w.POINT))
        declare(ui.GetDpiForWindow, w.UINT, w.HWND)
        declare(ui.GetForegroundWindow, w.HWND)
        declare(ui.GetAncestor, w.HWND, w.HWND, w.UINT)
        declare(ui.IsWindowVisible, w.BOOL, w.HWND)
        declare(ui.IsIconic, w.BOOL, w.HWND)
        declare(ui.IsChild, w.BOOL, w.HWND, w.HWND)
        declare(ui.WindowFromPoint, w.HWND, w.POINT)
        declare(ui.GetAsyncKeyState, w.SHORT, c.c_int)
        declare(
            ui.SendMessageTimeoutW,
            c.c_ssize_t,
            w.HWND,
            w.UINT,
            w.WPARAM,
            w.LPARAM,
            w.UINT,
            w.UINT,
            c.POINTER(c.c_size_t),
        )
        declare(k.OpenProcess, w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
        declare(k.CloseHandle, w.BOOL, w.HANDLE)
        declare(k.QueryFullProcessImageNameW, w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, ptr)

    @contextmanager
    def physical(self):
        old = self.ui.SetThreadDpiAwarenessContext(-4)
        if not old:
            raise DeviceError("无法确认 DPI 坐标系")
        try:
            yield
        finally:
            self.ui.SetThreadDpiAwarenessContext(old)

    def windows(self, parent=None):
        ids = []

        @self.callback
        def append(hwnd, _):
            ids.append(hwnd)
            return True

        if parent is None:
            self.ui.EnumWindows(append, 0)
        else:
            self.ui.EnumChildWindows(parent, append, 0)
        return ids

    def pid(self, hwnd):
        pid = w.DWORD()
        self.ui.GetWindowThreadProcessId(hwnd, c.byref(pid))
        return pid.value

    def executable(self, hwnd):
        handle = self.kernel.OpenProcess(0x1000, False, self.pid(hwnd))
        if not handle:
            return ""
        try:
            text = c.create_unicode_buffer(2048)
            count = w.DWORD(len(text))
            if not self.kernel.QueryFullProcessImageNameW(handle, 0, text, c.byref(count)):
                return ""
            return Path(text.value).name.lower()
        finally:
            self.kernel.CloseHandle(handle)

    def text(self, hwnd, cls=False):
        buf = c.create_unicode_buffer(256)
        fn = self.ui.GetClassNameW if cls else self.ui.GetWindowTextW
        fn(hwnd, buf, len(buf))
        return buf.value

    def describe(self, hwnd):
        rect, origin = w.RECT(), w.POINT()
        ui = self.ui
        parent = ui.GetAncestor(hwnd, 2)
        if (
            not parent
            or not ui.IsWindowVisible(hwnd)
            or ui.IsIconic(parent)
            or not ui.GetClientRect(hwnd, c.byref(rect))
            or not ui.ClientToScreen(hwnd, c.byref(origin))
        ):
            raise DeviceError("渲染窗口已隐藏、最小化或不存在")
        return dict(
            hwnd=hwnd,
            root_hwnd=parent,
            pid=self.pid(hwnd),
            dpi=ui.GetDpiForWindow(hwnd),
            x=origin.x,
            y=origin.y,
            width=rect.right,
            height=rect.bottom,
            foreground=ui.GetForegroundWindow() == parent,
        )

    def discover(self):
        rows = []
        with self.physical():
            for owner in self.windows():
                if not self.ui.IsWindowVisible(owner):
                    continue
                if self.executable(owner) not in {"dnplayer.exe", "ldplayer.exe"}:
                    continue
                for hwnd in self.windows(owner):
                    cls, title = self.text(hwnd, True), self.text(hwnd)
                    if cls not in {"RenderWindow", "subWin"} and title != "TheRender":
                        continue
                    try:
                        row = self.describe(hwnd)
                    except DeviceError:
                        continue
                    if row["width"] > 0 and row["height"] > 0:
                        row.update(title=self.text(owner), render_class=cls)
                        rows.append(row)
        return rows

    def bind(self, hwnd):
        if not any(row["hwnd"] == hwnd for row in self.discover()):
            raise DeviceError("句柄并非可见雷电渲染子窗口")
        with self.physical():
            self.info = self.describe(hwnd)
        if not self.info["foreground"]:
            raise DeviceError("请先把指定雷电窗口置于前台")
        return self.info

    def stopped(self):
        return bool(self.ui.GetAsyncKeyState(0x7B) & 0x8000)  # F12

    def _mapping_layer(self, hwnd):
        """9.1 自带透明键位层是独立顶层窗口。只承认同实例完整覆盖层。"""
        target = self.info
        if (
            not hwnd
            or self.text(hwnd, True) != "LDPlayerMotionMappingFrame"
            or self.ui.GetAncestor(hwnd, 3) != target["root_hwnd"]  # GA_ROOTOWNER
            or self.pid(hwnd) != target["pid"]
        ):
            return False
        layer = self.describe(hwnd)
        return all(layer[k] == target[k] for k in ("pid", "x", "y", "width", "height", "dpi"))

    def guard(self, point=None):
        with self.physical():
            r = self.info
            hwnd = r["hwnd"]
            if self.describe(hwnd) != r:
                raise DeviceError("渲染窗口位置、尺寸、DPI 或焦点改变")
            if point is None:
                points = [
                    (round((r["width"] - 1) * x), round((r["height"] - 1) * y))
                    for x in (0.02, 0.5, 0.98)
                    for y in (0.02, 0.5, 0.98)
                ]
            else:
                points = [point]
            checked = set()
            for u, v in points:
                actual = self.ui.WindowFromPoint(w.POINT(r["x"] + u, r["y"] + v))
                if actual == hwnd or self.ui.IsChild(hwnd, actual) or actual in checked:
                    continue
                if not self._mapping_layer(actual):
                    raise DeviceError("雷电画面被遮挡")
                checked.add(actual)

    def image(self):
        r = self.info
        with self.physical():
            box = r["x"], r["y"], r["x"] + r["width"], r["y"] + r["height"]
            # 屏幕像素只在内存内比对，不写入录像或发给模型。
            snap = ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")
        return cv2.cvtColor(np.asarray(snap), cv2.COLOR_RGB2BGR)

    def render(self):
        # 只允许抓取明确命名的子窗口，不把裁剪桌面得到的区域当作录像源。
        with self.physical():
            image = ImageGrab.grab(window=self.info["hwnd"]).convert("RGB")
        if image.size != (self.info["width"], self.info["height"]):
            raise DeviceError("窗口截图与已绑定的渲染尺寸不符")
        return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)

    def send(self, phase, point):
        with self.physical():
            hwnd = self.info["hwnd"]
            if phase != "cancel":
                self.guard(point)
            elif self.pid(hwnd) != self.info["pid"]:
                return
            x, y = point
            pressed = int(phase in ("down", "move"))
            if not self.ui.SendMessageTimeoutW(
                hwnd, _MOUSE[phase], pressed, (y << 16) | x, 0x22, 300, c.byref(c.c_size_t())
            ):
                raise DeviceError("渲染子窗口未及时响应鼠标消息")


def discover_windows():
    """只列出已存在且可见的雷电渲染窗口，不启动、切换窗口或连接 ADB。"""
    return _Win().discover() if os.name == "nt" else []


def _blank(image):
    return max(cv2.meanStdDev(image)[1].ravel()) < 4


def _image(png, size, *, allow_transition=False):
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise DeviceError("ADB 未返回原始 PNG")
    im = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if im is None or im.shape[1::-1] != size:
        raise DeviceError("模拟器分辨率与标定不一致，或 PNG 无法解码")
    if not allow_transition and _blank(im):
        raise DeviceError("黑屏或缺乏纹理，未采集")
    return im


def _match(adb, screen):
    """比较降采样后的像素。允许少量动画变化，检查缩放和遮挡。"""
    if screen.ndim != 3 or screen.size == 0:
        raise DeviceError("Windows 渲染区域不可见")
    left, right = (cv2.resize(im, (96, 54), interpolation=cv2.INTER_AREA) for im in (adb, screen))
    diff = cv2.absdiff(left, right)
    if diff.mean() > 19 or (diff.mean(axis=2) > 50).mean() > 0.12:
        raise DeviceError("指定 ADB 设备与雷电窗口显示内容不一致")
    return round(float(diff.mean()), 3)


class Device:
    """一局对应一个实例。录像中才允许上层调用已核验的单个手势。"""

    def __init__(self, adb, serial, package, hwnd, size, root):
        match = re.fullmatch(r"(?:127\.0\.0\.1:|emulator-)(\d{1,5})", serial, re.ASCII)
        if not match or not 0 < int(match[1]) < 65536:
            raise ValueError("只支持已连接的本地模拟器")
        if package not in _PACKAGES:
            raise ValueError("必须指定明日方舟国服或哔哩哔哩版包名")
        if type(hwnd) is not int or hwnd <= 0:
            raise ValueError("必须明确选择一个渲染子句柄")
        self.size = tuple(size)
        if (
            len(size) != 2
            or any(type(v) is not int or v % 2 for v in size)
            or not 64 <= size[1] < size[0] <= 8192
        ):
            raise ValueError("需明确指定横屏偶数分辨率")
        self.adb = Path(adb).resolve()
        self.serial, self.package, self.hwnd = serial, package, hwnd
        self.root = Path(root)
        self.started = None
        self._lock = threading.Lock()
        self._halt = threading.Event()
        self._error = None
        self._thread = self._video = self._win = None
        self._video_idx = self._sample_idx = self._gesture_idx = 0
        self._last_video = self._observed = None
        self._transport = self._mode = None
        self._sample_times = []
        self._can_load = False
        self._loading_until = 0.0
        self._dark = threading.Event()

    def _run(self, *args):
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("ADB_", "ANDROID_ADB_", "DEEPSEEK_"))
        }
        try:
            return subprocess.run(
                [str(self.adb), "-s", self.serial, *args],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=4,
                check=True,
            ).stdout
        except (subprocess.SubprocessError, OSError) as exc:
            raise DeviceError("指定 ADB 设备不可用或响应超时") from exc

    def _png(self):
        # 雷电 4 附带的 adb 1.0.31 无 exec-out，shell 经 PTY 输出还会 LF → CRLF。
        if self._transport == "exec-out":
            return self._run("exec-out", "screencap", "-p")
        if self._transport is None:
            try:
                png = self._run("exec-out", "screencap", "-p")
            except DeviceError:
                png = b""
            if png.startswith(b"\x89PNG\r\n\x1a\n"):
                self._transport = "exec-out"
                return png
        png = self._run("shell", "screencap", "-p")
        if png.startswith(b"\x89PNG\r\r\n\x1a\r\n"):
            png = png.replace(b"\r\n", b"\n")
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise DeviceError("ADB 两种截屏方式均未返回有效 PNG")
        self._transport = "shell"
        return png

    def _focus(self):
        report = self._run("shell", "dumpsys", "window").decode("utf-8", "replace")
        lines = [line.strip() for line in report.splitlines() if "mCurrentFocus=" in line]
        if (
            len(lines) != 1
            or not re.search(r"\s" + re.escape(self.package) + r"/[^\s}]+", lines[0])
            or re.search(r"\b(?:mInputShown|mImeWindowVisible)=true\b", report)
        ):
            raise DeviceError("Android 前台非指定明日方舟客户端，或有系统界面")
        return lines[0]

    def __enter__(self):
        if self.started is not None:
            raise DeviceError("设备会话不可复用")
        self.root.mkdir(parents=True, exist_ok=True)
        for name in (
            "device.json",
            "run.avi",
            "video.jsonl",
            "pointer.jsonl",
            "video_summary.json",
        ):
            if (self.root / name).exists():
                raise FileExistsError(f"已存在 {name}，请使用新的局号")
        self.started = time.monotonic()
        self._win = _Win()
        self.check_stop()
        self.window = self._win.bind(self.hwnd)
        self._win.guard()
        rw, rh = self.window["width"], self.window["height"]
        if not 64 <= rh < rw <= 32767 or abs(rw / rh - self.size[0] / self.size[1]) > 0.012:
            raise DeviceError("渲染窗口比例与安卓原屏不一致，请排除黑边、工具栏或旋转")
        self._app = self._focus()
        package_info = self._run("shell", "dumpsys", "package", self.package).decode(
            "utf8", "replace"
        )
        game_version = re.search(r"\bversionName=(\S+)", package_info)
        info = dict(
            started_monotonic=self.started,
            utc=datetime.now(UTC).isoformat(),
            serial=self.serial,
            package=self.package,
            package_version=game_version[1] if game_version else None,
            android_version=self._run("shell", "getprop", "ro.build.version.release")
            .decode()
            .strip(),
            size=self.size,
            window=self.window,
            model=self._run("shell", "getprop", "ro.product.model").decode().strip(),
            density=self._run("shell", "wm", "density").decode().strip(),
            fps=FPS,
            codec="MJPG",
            source="adb_screencap",
            recording_source="see video.jsonl",
            input="win32_render_child",
        )
        with (self.root / "device.json").open("x", encoding="utf8") as stream:
            json.dump(info, stream, ensure_ascii=False, indent=2)
        return self

    def _ms(self):
        return int((time.monotonic() - self.started) * 1000)

    def _event(self, name, **payload):
        with (self.root / name).open("a", encoding="utf8") as log:
            log.write(json.dumps(dict(t_ms=self._ms(), **payload), ensure_ascii=False) + "\n")

    def check_stop(self):
        if self._error:
            raise DeviceError("连续采集已停止，请检查设备记录") from self._error
        if (
            self._halt.is_set()
            or (self.root / "STOP").exists()
            or (self._win is not None and self._win.stopped())
        ):
            self._halt.set()
            raise InterruptedError("设备已停止，收到 STOP、F12 或会话关闭信号")

    def _check(self):
        self.check_stop()
        if self._win is None:
            raise DeviceError("设备尚未进入会话")
        self._win.guard()
        if self._focus() != self._app:
            raise DeviceError("Android 目标 Activity 改变")
        self.check_stop()
        self._win.guard()

    def loading(self, seconds=20):
        """演习确认后允许一次有界的无输入转场。黑屏留在录像里，不作为策略帧。"""
        if not self._can_load or not 0 < seconds <= 20:
            raise DeviceError("仅能在确认点击后开启一次不超过 20 秒的加载等待")
        self.check_stop()
        self._can_load = False
        self._observed = None
        self._loading_until = time.monotonic() + seconds

    def _screen(self, image):
        self._win.guard()
        dark = _blank(image)
        if dark:
            self._dark.set()
            if time.monotonic() >= self._loading_until:
                raise DeviceError("黑屏或加载超时，停止输入")
        display = self._win.image()
        self._check()
        if dark:
            return True, None
        if _blank(display):
            self._dark.set()
            if time.monotonic() < self._loading_until:
                return True, None
            raise DeviceError("渲染区域黑屏")
        try:
            return False, _match(image, display)
        except DeviceError:
            # 旧版 ADB 在转场期间可能读到上一屏。此时不接受、不存储不一致的帧。
            if time.monotonic() >= self._loading_until:
                raise
            self._dark.set()
            return True, None

    def _read(self):
        with self._lock:
            self._check()
            tick = self._ms()
            png = self._png()
            at = self._ms()
            if at - tick > 3000:
                raise DeviceError("截图传输超过 3 秒，丢弃过期帧")
            image = _image(png, self.size, allow_transition=True)
            dark, error = self._screen(image)
            if self._video is not None:
                if self._mode is None:
                    try:
                        probe = self._win.render()
                        _match(image, probe)
                        if _blank(probe):
                            raise DeviceError("渲染子窗口不支持直接截图")
                    except (DeviceError, TypeError, OSError):
                        self._mode = "adb"
                    else:
                        self._mode = "win32"
                if (self._mode == "adb" or self._last_video is None) and (
                    not dark or _blank(image)
                ):
                    self._append(image, tick, at, png, error, "adb")
            return (None if dark else png), at

    def _render_sample(self):
        self._check()
        tick = self._ms()
        image = self._win.render()
        at = self._ms()
        dark, error = self._screen(image)
        if dark and not _blank(image):
            return
        if image.shape[1::-1] != self.size:
            image = cv2.resize(image, self.size, interpolation=cv2.INTER_LINEAR)
        self._append(image, tick, at, image, error, "win32")

    def capture(self):
        """读取当前帧，绝不拿录像缓存替代新观察。"""
        try:
            self._observed = None
            while True:
                self._dark.clear()
                png, stamp = self._read()
                if png is not None and not self._dark.is_set():
                    self._observed = stamp
                    return png
                self.check_stop()
                time.sleep(0.05)
        except BaseException:
            self._halt.set()
            raise

    def _append(self, image, start, at, raw, error, source):
        # AVI 是恒定帧率，每时隙最多写入一帧。空档只保持已知画面。
        if self._last_video is None:
            self._video_start = at
        target = round((at - self._video_start) * FPS / 1000)
        while self._video_idx < target:
            self._video.write(self._last_video)
            self._video_idx += 1
        inserted = self._video_idx == target
        if inserted:
            self._video.write(image)
            self._video_idx += 1
            self._last_video = image
        self._sample_idx += 1
        self._sample_times.append(at)
        self._event(
            "video.jsonl",
            sample=self._sample_idx,
            video_frame=target,
            inserted=inserted,
            source=source,
            transition=error is None,
            transport=self._transport,
            capture_start_ms=start,
            capture_end_ms=at,
            video_ms=target * 1000 // FPS,
            sha256=hashlib.sha256(raw).hexdigest(),
            display_error=error,
        )

    def _poll(self):
        while not self._halt.is_set():
            start = time.monotonic()
            try:
                if self._mode == "win32":
                    self._render_sample()
                else:
                    self._read()
            except InterruptedError:
                return
            except Exception as exc:
                self._error = exc
                self._halt.set()
                self._event("video.jsonl", error=str(exc))
                return
            # 给同一局的实时复读留出获取锁的机会。
            self._halt.wait(max(0.008, 1 / FPS - (time.monotonic() - start)))

    def record(self):
        if self._win is None or self._video is not None:
            raise DeviceError("需先进入设备会话且一局只能开始一次录像")
        self.check_stop()
        self._video = cv2.VideoWriter(
            str(self.root / "run.avi"), cv2.VideoWriter_fourcc(*"MJPG"), FPS, self.size
        )
        if not self._video.isOpened():
            self._halt.set()
            raise DeviceError("无法创建录像")
        self._read()
        self._thread = threading.Thread(target=self._poll, name="ark-recorder", daemon=True)
        self._thread.start()

    def _map(self, pos):
        if len(pos) != 2 or not all(
            type(k) is int and 0 <= k < n for k, n in zip(pos, self.size, strict=True)
        ):
            raise ValueError("仅允许安卓内容区内的整数像素")
        return tuple(
            round(k * (self.window[axis] - 1) / (n - 1))
            for k, n, axis in zip(pos, self.size, ("width", "height"), strict=True)
        )

    def _send(self, phase, pos):
        point = self._map(pos)
        if phase != "cancel":
            self.check_stop()
            if self._dark.is_set():
                raise DeviceError("黑屏期间禁止发送输入")
        stamp = self._ms()
        self._win.send(phase, point)
        self._event(
            "pointer.jsonl",
            send_start_ms=stamp,
            gesture=self._gesture_idx,
            phase=phase,
            android=pos,
            render=point,
            screen=[point[0] + self.window["x"], point[1] + self.window["y"]],
        )

    def tap(self, pos):
        self._gesture(pos, None, None)
        self._can_load = True

    def drag(self, start, end, check):
        if not callable(check) or tuple(start) == tuple(end):
            raise ValueError("拖动需要不同的起点和终点，并提供松手前的视觉核验")
        self._gesture(start, end, check)

    def _gesture(self, start, end, check):
        self.check_stop()
        if self._thread is None or not self._thread.is_alive() or self._observed is None:
            raise DeviceError("需先开始录像，并在每次操作前核验新截图")
        self._map(start)
        if end is not None:
            self._map(end)
        self._check()
        self._can_load = False
        self._loading_until = 0.0
        observed, self._observed = self._observed, None
        if self._ms() - observed > 1500:
            raise DeviceError("前置观察超过 1500 毫秒，拒绝过期输入")
        self._gesture_idx += 1
        held = True
        try:
            self._send("down", start)
            time.sleep(0.065)
            if end is not None:
                for i in range(1, 15):
                    p = tuple(round(a + (b - a) * i / 14) for a, b in zip(start, end, strict=True))
                    self._send("move", p)
                    time.sleep(0.016)
                time.sleep(0.09)
                png, tick = self._read()
                ok = check(png)
                self._event(
                    "pointer.jsonl",
                    gesture=self._gesture_idx,
                    phase="verify",
                    sha256=hashlib.sha256(png).hexdigest(),
                    accepted=ok is True,
                )
                if ok is not True:
                    raise DeviceError("松手前视觉核验失败，终止拖动")
                self._check()
                if self._ms() - tick > 1500:
                    raise DeviceError("松手前截图过期，终止拖动")
            else:
                self._check()
            self._send("up", start if end is None else end)
            held = False
        finally:
            if held:
                self._halt.set()
                self._send("cancel", (0, 0))

    def _finish_video(self):
        self._video.release()
        if not self._sample_times:
            return False
        cap = cv2.VideoCapture(str(self.root / "run.avi"))
        try:
            count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            first = cap.read()[0]
            last = (
                first
                if count == 1
                else bool(count and cap.set(cv2.CAP_PROP_POS_FRAMES, count - 1) and cap.read()[0])
            )
        finally:
            cap.release()
        times = self._sample_times
        elapsed = times[-1] - times[0]
        valid = bool(count == self._video_idx and first and last)
        stats = dict(
            mode=self._mode,
            first_ms=times[0],
            last_ms=times[-1],
            samples=len(times),
            observed_fps=round((len(times) - 1) * 1000 / elapsed, 3) if elapsed else None,
            largest_gap_ms=max((b - a for a, b in zip(times, times[1:])), default=None),
            encoded_frames=count,
            encoded_fps=FPS,
            checked_endpoints=valid,
            capture_error=str(self._error) if self._error else None,
        )
        with (self.root / "video_summary.json").open("x", encoding="utf8") as stream:
            json.dump(stats, stream, ensure_ascii=False, indent=2)
        return valid

    def __exit__(self, kind, value, tb):
        self._halt.set()
        if self._thread is not None:
            self._thread.join()
        valid = self._video is None or self._finish_video()
        if kind is None and self._error:
            raise DeviceError("录像线程中止") from self._error
        if kind is None and not valid:
            raise DeviceError("录像文件未通过帧数或首末帧复核")
