"""复算随包实机、图层、公开截图与局部坐标证据。全程离线。"""

import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from ark.hud import report
from ark.ld9 import read, review
from ark.public_grid import run
from ark.transfer_report import analyze
from ark.trial import check_trial
from ark.verify import require, verify


def audit(root=Path("runs")):
    client = root / "ark9-check"
    record = verify(client)
    machine = read(client / "device.json")
    cfg = read(client / "steady/settings.json")
    require(cfg["resolution"] == machine["size"] == [1280, 720], "设备尺寸不符")
    require(machine["android"] == "9", "设备版本不符")
    require(
        cfg["cpu"] == 2 and cfg["memory_mb"] == 3072 and cfg["dpi"] == 240, "CPU、内存或密度不一致"
    )
    require(cfg["instance_fps"] == cfg["global_fps"] == 30, "配置限帧值不符")
    windows = [w for w in machine["windows"] if w["render_class"] == "RenderWindow"]
    require(
        len(windows) == 1 and [windows[0][k] for k in ("width", "height")] == machine["size"],
        "未识别匹配的唯一雷电窗口",
    )
    perf = review(client / "steady")
    hud = report(root / "ark-hud")
    require(hud == read(root / "ark-hud/summary.json"), "读数复算与存档不一致")
    with TemporaryDirectory() as temp:
        grid = run(root / "ark-hud/inputs", Path(temp))
    original = read(root / "ark-grid/report.json")
    for group in ("fit", "holdout"):
        for key in ("n", "mean_px", "max_px", "mean_cells", "max_cells"):
            require(
                math.isclose(original[group][key], grid[group][key], abs_tol=1e-5), "网格误差不符"
            )
    saved = read(root / "ark-transfer/summary.json")
    folders = sorted(p for p in root.glob("ark-p1*") if p.is_dir())
    rows = [analyze(f) for f in folders]
    require(rows and json.loads(json.dumps(rows)) == saved["trials"], "补测记录与汇总不一致")
    for key, value in saved["totals"].items():
        require(sum(row[key] for row in rows) == value, "补测合计与记录不一致")
    return dict(
        verified=True,
        local_device=record,
        settings=cfg,
        above_30_observed=perf["above_30_observed"],
        static_hud=dict(
            fields=hud["fields"],
            distinct_calls=hud["distinct_calls"],
            results=hud["totals"],
            posthoc_correct=hud["posthoc_correct"],
        ),
        public_ground_holdout={k: v for k, v in grid["holdout"].items() if k != "points"},
        practice=check_trial(root),
        transfer=[
            {
                k: r[k]
                for k in [
                    "run",
                    "stage",
                    "status",
                    "stars",
                    "confirmed_count",
                    "api_calls",
                    "cost_micro_cny",
                ]
            }
            for r in rows
        ],
        note="复核实机演习和静帧实验记录的内部一致性。开发与复测场次不计入正式组间胜率。",
    )


if __name__ == "__main__":
    print(json.dumps(audit(), ensure_ascii=False, indent=2))
