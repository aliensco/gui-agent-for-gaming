"""雷电 9 的只读帧时间与参数复查。无截图、无模型调用、无输入。"""

import argparse
import json
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree

from ark.connection import CN, adb_path, choose, command, local_serials

LAYER = f"SurfaceView - {CN}/com.u8.sdk.U8UnityContext#0"
PENDING = 2**63 - 1


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)


def profile(folder):
    """仅读取白名单设置，忽略设备标识、应用数据和共享路径。"""
    vm = folder / "vms"
    single = read(vm / "config/leidian0.config")
    multi = read(vm / "config/leidians.config")
    hw = ElementTree.parse(vm / "leidian0/leidian.vbox")
    screen = single["advancedSettings.resolution"]
    return dict(
        instance=0,
        resolution=[screen["width"], screen["height"]],
        dpi=single["advancedSettings.resolutionDpi"],
        cpu=int(hw.find(".//{*}CPU").attrib.get("count", "1")),
        memory_mb=int(hw.find(".//{*}Memory").attrib["RAMSize"]),
        instance_fps=single.get("basicSettings.fps"),
        high_fps=single.get("basicSettings.heightFrameRate"),
        global_fps=multi.get("framesPerSecond"),
    )


def parse(raw):
    lines = raw.decode("ascii").splitlines()
    if not lines or not lines[0].isdigit() or int(lines[0]) <= 0:
        raise ValueError("SurfaceFlinger 未提供刷新周期")
    rows = [line.split() for line in lines[1:] if line.strip()]
    if not rows or any(len(row) != 3 for row in rows):
        raise ValueError("未取得指定官服游戏图层的呈现时间")
    return dict(
        utc=datetime.now(UTC).isoformat(),
        vsync_ns=int(lines[0]),
        present_ns=[int(row[1]) for row in rows],
    )


def summarize(samples):
    if not samples:
        raise ValueError("无帧时间样本")
    # 环形缓冲会重复出现旧帧，分窗口分析，不对空窗、应用加载停顿进行插值。
    history = set()
    windows = []
    for sample in samples:
        times = sorted({t for t in sample["present_ns"] if 0 < t < PENDING})
        if not times:
            continue
        fresh = len(set(times) - history)
        history.update(times)
        if len(times) < 2:
            continue
        diffs = [(b - a) / 1e6 for a, b in zip(times, times[1:], strict=False)]
        windows.append(
            dict(
                utc=sample["utc"],
                vsync_hz=round(1e9 / sample["vsync_ns"], 2),
                new_timestamps=fresh,
                count=len(times),
                span_ms=round((times[-1] - times[0]) / 1e6, 2),
                median_ms=round(statistics.median(diffs), 3),
                max_gap_ms=round(max(diffs), 3),
                buffer_fps=round(1e9 * (len(times) - 1) / (times[-1] - times[0]), 2),
            )
        )
    if not windows:
        raise ValueError("有效的呈现时间戳不足")
    # 只有采样后增加的、覆盖足够长时间的窗口用于判断。该诊断不能证明战斗帧率。
    fresh_windows = [w for w in windows[1:] if w["new_timestamps"] >= 15 and w["span_ms"] >= 1000]
    return dict(
        layer=LAYER,
        distinct_timestamps=len(history),
        windows=windows,
        above_30_observed=any(w["buffer_fps"] > 31 for w in fresh_windows)
        if fresh_windows
        else None,
        note="安卓图层历史窗口可重叠。不能用作主机显示帧率、战斗稳帧或自动通关证明。",
    )


def collect(adb, folder, count):
    if not 2 <= count <= 60:
        raise ValueError("采样次数须在 2–60 之间")
    adb = adb_path(adb)
    if choose(local_serials(adb), "本地模拟器") != "emulator-5554":
        raise ValueError("本命令只检查单开的雷电 9 默认实例 0")
    selected = profile(adb.parent)
    folder.mkdir(parents=True, exist_ok=False)
    save(folder / "settings.json", selected)
    samples = []
    for i in range(count):
        raw = command(
            adb, "-s", "emulator-5554", "shell", f"dumpsys SurfaceFlinger --latency '{LAYER}'"
        )
        sample = parse(raw)
        save(folder / f"sample-{i}.json", sample)
        samples.append(sample)
        if i < count - 1:
            time.sleep(1)
    summary = summarize(samples)
    save(folder / "summary.json", summary)
    return dict(settings=selected, **summary)


def review(folder):
    paths = sorted(folder.glob("sample-*.json"), key=lambda path: int(path.stem.split("-")[-1]))
    report = summarize([read(path) for path in paths])
    if (folder / "summary.json").exists() and read(folder / "summary.json") != report:
        raise ValueError("已存摘要和重新计算的帧时间不一致")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    task = parser.add_mutually_exclusive_group(required=True)
    task.add_argument("--out", type=Path, help="实时采样到一个新目录")
    task.add_argument("--review", type=Path, help="离线复核时间戳，不连接设备")
    parser.add_argument("--adb", type=Path)
    parser.add_argument("--count", type=int, default=7)
    args = parser.parse_args()
    result = review(args.review) if args.review else collect(args.adb, args.out, args.count)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
