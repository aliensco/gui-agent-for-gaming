"""默认只汇总随附耗时。--stage 交替实测 MuMu 0 的三种截图方式，不操作游戏。"""

import argparse
import csv
import json
import subprocess
from itertools import permutations
from pathlib import Path
from time import monotonic

import cv2
import numpy as np

from ark import round2
from ark.connection import CN
from ark.formal import speed_of
from ark.pilot import must
from evolution.d_capture import capture

DATA = Path(__file__).resolve().parents[1] / "docs" / "d-vision"
LEVELS = ("2-2", "2-4", "2-5", "2-6", "3-1")
FOCUS = CN + "/com.u8.sdk.U8UnityContext"
STOP = Path("runs/d-android/STOP")
TOOL = Path("/Applications/MuMuPlayer.app/Contents/MacOS/mumutool")


def device_port(index, tool=TOOL):
    must(type(index) is int and index >= 0, "需要明确指定 MuMu 实例编号")
    data = json.loads(subprocess.check_output([str(tool), "info", str(index)], timeout=8))
    must(data.get("errcode") == 0, f"MuMu 未就绪，错误码 {data.get('errcode')}")
    entry = data["return"]
    must(entry["index"] == index and entry["state"] == "running", "MuMu 实例尚未启动")
    port = entry.get("adb_port")
    must(type(port) is int and 1024 <= port <= 65535, "缺少 MuMu 的本机 ADB 端口")
    return port


def connect(index=0):
    from adb_shell.adb_device import AdbDeviceTcp

    device = AdbDeviceTcp("127.0.0.1", port=device_port(index), default_transport_timeout_s=6)
    try:
        must(device.connect(auth_timeout_s=2), "ADB 连接失败")
        must(device.shell("getprop sys.boot_completed").strip() == "1", "安卓正在启动")
        must("package:" + CN in device.shell("pm list packages " + CN).splitlines(), "官服未安装")
        return device
    except Exception:
        device.close()
        raise


def bench(stage):
    must(stage in LEVELS and not STOP.exists(), "关卡未登记或已停止")
    device = connect()

    def check():
        must(not STOP.exists(), "停止")
        focus = device.shell("dumpsys window | grep mCurrentFocus")
        must(" " + FOCUS + "}" in focus, "安卓前台已变化")

    try:
        measurements = []
        for order in permutations(["png", "raw", "shared"]):
            for mode in order:
                start = monotonic()
                check()
                begin = monotonic()
                im = capture(device, mode)
                read = monotonic()
                check()
                end = monotonic()
                valid = round2.practice(im) and round2.maps.anchors(stage, im)["map_ok"]
                if not valid:
                    return measurements
                # 同一份原始帧在本地走原 PNG 编解码，逐像素相等才可作为替代。
                encoded = cv2.imencode(".png", im, [cv2.IMWRITE_PNG_COMPRESSION, 2])[1]
                identical = np.array_equal(im, cv2.imdecode(encoded, 1))
                must(identical, "像素变化")
                measurements.append(
                    dict(
                        stage=stage,
                        mode=mode,
                        ms=round(1000 * (read - begin), 2),
                        checked_ms=round(1000 * (end - start), 2),
                        match=identical,
                        speed=speed_of(im),
                    )
                )
        return measurements
    finally:
        device.close()


def stats(ms):
    median, p95 = np.percentile(ms, [50, 95]).round(2).tolist()
    return dict(
        n=len(ms),
        under100=sum(t < 100 for t in ms),
        median=median,
        p95=p95,
        maximum=max(ms),
    )


def summary():
    with (DATA / "capture.csv").open(encoding="utf-8", newline="") as f:
        samples = list(csv.DictReader(f))
    modes = ("png", "raw", "shared")
    must(len(samples) == 90 and all(r["match"] == "True" for r in samples), "样本缺失或像素变化")
    for stage in LEVELS:
        order = [r["mode"] for r in samples if r["stage"] == stage]
        must(order == [m for seq in permutations(modes) for m in seq], "交替次序异常")

    result = {}
    for mode in modes:
        result[mode] = {
            k: stats([float(r[k]) for r in samples if r["mode"] == mode])
            for k in ["ms", "checked_ms"]
        }
    frames = json.loads((DATA / "capture-frames.json").read_text(encoding="utf-8"))
    must(set(frames) == set(LEVELS), "实测关卡不全")
    result["practice_shared_ms"] = stats([t for row in frames.values() for t in row])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=LEVELS, help="只在已进入本关演习的 MuMu 0 上采样")
    args = parser.parse_args()
    if args.stage:
        records = bench(args.stage)
        must(len(records) == 18, "演习结束或画面不符，本轮数据不完整")
        print(json.dumps(records, indent=2))
    else:
        print(json.dumps(summary(), indent=2))
