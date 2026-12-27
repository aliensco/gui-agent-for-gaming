"""只发现本机已有的雷电设备。无账号、无桌面截图、无外部上传。"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np

from agents.deepseek_client import APIError, read_key
from ark.device import Device, discover_windows

CN = "com.hypergryph.arknights"
BILI = CN + ".bilibili"


def adb_path(value=None):
    if value:
        options = [value]
    else:
        options = [
            os.getenv("ARK_ADB"),
            "C:/leidian/LDPlayer9/adb.exe",
            "C:/leidian/LDPlayer14/adb.exe",
            "C:/leidian/LDPlayer/adb.exe",
            "C:/leidian/LDPlayer4/adb.exe",
            shutil.which("adb"),
        ]
    for item in options:
        if item and Path(item).is_file():
            return Path(item).resolve()
    raise FileNotFoundError("未找到 ADB，请指定 --adb 或 ARK_ADB")


def command(adb, *args, timeout=12):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("ADB_", "ANDROID_ADB_", "DEEPSEEK_"))
    }
    return subprocess.run(
        [str(adb), *args],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=timeout,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout


def choose(items, label):
    if len(items) != 1:
        raise ValueError(f"{label} 匹配到 {len(items)} 项，需要唯一匹配")
    return items[0]


def local_serials(adb):
    raw = command(adb, "devices").decode(errors="replace")
    return re.findall(r"^((?:127\.0\.0\.1:|emulator-)[0-9]{1,5})\s+device\b", raw, re.M)


def decode_png(data):
    if data.startswith(b"\x89PNG\r\r\n\x1a\r\n"):
        data = data.replace(b"\r\n", b"\n")
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("设备未返回 PNG")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None or max(cv2.meanStdDev(img)[1].ravel()) < 4:
        raise ValueError("画面无法解码或黑屏")
    return img


def diagnostic(adb=None, serial=None, frames=False):
    """默认仅查前台与设备。--frames 只统计尺寸、用时和像素差，不存屏幕内容。"""
    adb = adb_path(adb)
    devices = local_serials(adb)
    serial = choose([d for d in devices if not serial or serial == d], "本地模拟器")

    def shell(*args):
        return command(adb, "-s", serial, "shell", *args).decode("utf-8", "replace").strip()

    packages = {}
    # 新版 ADB 会转发 pm path 对缺席的另一个渠道包返回的退出码 1。
    # 一次查询两个渠道，保留真正的离线、权限与传输错误。
    names = shell("pm", "list", "packages", CN).splitlines()
    for pkg in (CN, BILI):
        if f"package:{pkg}" in (line.strip() for line in names):
            info = shell("dumpsys", "package", pkg)
            version = re.search(r"\bversionName=(\S+)", info)
            packages[pkg] = version[1] if version else "unknown"
    focus = re.findall(r"mCurrentFocus=[^\n]*?\s([\w.]+)/", shell("dumpsys", "window", "windows"))
    active = focus[0] if len(focus) == 1 and focus[0] in packages else None
    size = re.findall(r"(\d+)x(\d+)", shell("wm", "size"))
    if not size:
        raise ValueError("未读到设备尺寸")
    try:
        read_key()
        key_available = True
    except APIError:
        key_available = False
    result = dict(
        adb=str(adb),
        serial=serial,
        android=shell("getprop", "ro.build.version.release"),
        abi=shell("getprop", "ro.product.cpu.abilist"),
        size=list(map(int, size[-1])),
        density=shell("wm", "density"),
        installed=packages,
        active=active,
        windows=discover_windows(),
        key_in_default_locations=key_available,
    )
    if frames:
        samples = []
        legacy = False
        for _ in range(2):
            tick = time.monotonic()
            if not legacy:
                try:
                    data = command(adb, "-s", serial, "exec-out", "screencap", "-p")
                except subprocess.CalledProcessError:
                    legacy = True
            if legacy:
                data = command(adb, "-s", serial, "shell", "screencap", "-p")
            im = decode_png(data)
            if list(im.shape[1::-1]) != result["size"]:
                raise ValueError("安卓尺寸与采集尺寸不同")
            samples.append((cv2.resize(im, (160, 90)), round((time.monotonic() - tick) * 1000)))
        result.update(
            mode="shell" if legacy else "exec-out",
            observed_ms=[n for _, n in samples],
            mean_pixel_change=round(float(cv2.absdiff(samples[0][0], samples[1][0]).mean()), 3),
            note="不存储画面。此项仅验证截图通路，不能证明已进入战斗。",
        )
    return result


def connect(opts, root, wait=12):
    info = diagnostic(opts.get("adb"), opts.get("serial"))
    pkg = opts.get("package") or choose(list(info["installed"]), "明日方舟安装包")
    if pkg not in info["installed"]:
        raise ValueError("指定客户端未安装")
    requested = opts.get("hwnd")
    rows = [
        r
        for r in info["windows"]
        if (r["hwnd"] == requested if requested else r["render_class"] == "RenderWindow")
    ]
    window = choose(rows, "雷电渲染子窗口")
    if not window["foreground"]:
        print(f"请在 {wait} 秒内切到雷电窗口，保证完整可见。F12 可停止。", flush=True)
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if any(w["hwnd"] == window["hwnd"] and w["foreground"] for w in discover_windows()):
                break
            time.sleep(0.25)
        else:
            raise TimeoutError("雷电不在前台")
    if "size" in opts and list(opts["size"]) != info["size"]:
        raise ValueError("会话标定尺寸与安卓原屏不符")
    return Device(info["adb"], info["serial"], pkg, window["hwnd"], info["size"], root)


def sample(opts, root, seconds=0):
    """首次标定不需要现有 profile。仅采集用户指定的客户端并保存在本机。"""
    if not 0 <= seconds <= 600:
        raise ValueError("采集时间应在 0–600 秒")
    root.mkdir(exist_ok=False, parents=True)
    with connect(opts, root) as device:
        started = time.monotonic()
        index = 0
        with (root / "frames.jsonl").open("x", encoding="utf-8") as log:
            while True:
                data = device.capture()
                index += 1
                name = f"capture-{index:05}.png"
                (root / name).write_bytes(data)
                item = dict(
                    frame_id=index,
                    image=name,
                    size=list(device.size),
                    t_ms=round((time.monotonic() - device.started) * 1000),
                    sha256=hashlib.sha256(data).hexdigest(),
                )
                log.write(json.dumps(item, ensure_ascii=False) + "\n")
                log.flush()
                if time.monotonic() - started >= seconds:
                    break
                time.sleep(0.05)
    return dict(local_only=True, frames=index, folder=str(root))
