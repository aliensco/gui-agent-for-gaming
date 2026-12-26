"""BlueStacks 5. Coordinates are physical pixels relative to the client area."""

import ctypes
from pathlib import PureWindowsPath
from time import monotonic, sleep

import cv2
import numpy as np
import win32api
import win32con
import win32gui
import win32process
from PIL import ImageGrab

from .platform_io import desktop


def dpi_aware():
    # Use the same pixel units for ClientToScreen, grabs and mouse input.
    if not ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4)):
        raise RuntimeError("per-monitor DPI awareness unavailable")


def player_pid(hwnd):
    if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
        return None
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    try:
        h = win32api.OpenProcess(
            win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ, False, pid
        )
        try:
            exe = win32process.GetModuleFileNameEx(h, 0)
        finally:
            h.Close()
    except win32api.error:
        return None
    if PureWindowsPath(exe).name.lower() == "hd-player.exe":
        return pid
    return None


def client_rect(hwnd):
    _, _, w, h = win32gui.GetClientRect(hwnd)
    x, y = win32gui.ClientToScreen(hwnd, (0, 0))
    return x, y, w, h


def players():
    dpi_aware()
    result = {}

    def collect(hwnd, _):
        if player_pid(hwnd):
            rect = client_rect(hwnd)
            if rect[2] > rect[3] >= 300:
                result[hwnd] = rect
        return True

    win32gui.EnumWindows(collect, None)
    return result


def obstructed(hwnd, rect):
    x, y, w, h = rect
    other = win32gui.GetWindow(hwnd, win32con.GW_HWNDPREV)
    while other:
        if win32gui.IsWindowVisible(other) and not win32gui.IsIconic(other):
            left, t, r, b = win32gui.GetWindowRect(other)
            if left < x + w and r > x and t < y + h and b > y and r > left and b > t:
                return True
        other = win32gui.GetWindow(other, win32con.GW_HWNDPREV)
    return False


class Window:
    def __init__(self, wid, crop):
        dpi_aware()
        self.wid = wid
        self.pid = player_pid(wid)
        if not self.pid:
            raise RuntimeError("expected a visible BlueStacks HD-Player.exe window")
        self.original = client_rect(wid)
        x, y, w, h = self.original
        left, top, right, bottom = crop
        if min(crop) < 0 or left + right >= w or top + bottom >= h:
            raise ValueError("invalid crop")
        self.rect = x + left, y + top, w - left - right, h - top - bottom
        self.scale = self.rect[2:]

    def guard(self):
        dpi_aware()
        if win32api.GetAsyncKeyState(win32con.VK_ESCAPE) & 0x8000:
            raise RuntimeError("escape")
        if win32gui.GetForegroundWindow() != self.wid:
            raise RuntimeError("lost focus")
        if player_pid(self.wid) != self.pid or client_rect(self.wid) != self.original:
            raise RuntimeError("window changed")
        if obstructed(self.wid, self.rect):
            raise RuntimeError("obstructed")

    def grab(self):
        self.guard()
        x, y, w, h = self.rect
        image = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
        self.guard()
        if image.size != self.scale:
            raise RuntimeError("scale changed")
        return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)

    def close(self):
        pass


class Mouse:
    def __init__(self, recorder):
        self.rec = recorder

    def gesture(self, start, end=None, duration=0.35):
        win = self.rec.window
        a = desktop(win.rect, win.scale, start)
        b = desktop(win.rect, win.scale, end if end is not None else start)

        def move(point):
            if self.rec.stop.is_set():
                raise RuntimeError("stopped")
            win.guard()
            owner = win32gui.WindowFromPoint(point)
            if owner != win.wid and not win32gui.IsChild(win.wid, owner):
                raise RuntimeError("target not in game")
            win32api.SetCursorPos(point)
            if win32api.GetCursorPos() != point:
                raise RuntimeError("cursor moved")

        self.rec.log("gesture", start=start, end=end, desktop_start=a, desktop_end=b)
        if win32api.GetAsyncKeyState(win32con.VK_LBUTTON) & 0x8000:
            raise RuntimeError("mouse busy")
        move(a)
        win.guard()
        if win32api.GetCursorPos() != a:
            raise RuntimeError("cursor moved")
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
        try:
            sleep(0.06)
            if end is not None:
                count = max(1, round(duration * 50))
                began = monotonic()
                for i in range(1, count + 1):
                    point = tuple(round(x + (y - x) * i / count) for x, y in zip(a, b))
                    move(point)
                    sleep(max(0, began + duration * i / count - monotonic()))
        finally:
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
