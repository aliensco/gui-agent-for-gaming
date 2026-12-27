"""明日方舟现场入口。诊断与采样不产生游戏输入。"""

import argparse
import json
import sys
from pathlib import Path

from ark.brain import Brain, BrainError, probe
from ark.cloud import client_for
from ark.connection import diagnostic, sample
from ark.live import load_config, run, write


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    sp = p.add_subparsers(dest="cmd", required=True)
    for name in ("doctor", "sample"):
        task = sp.add_parser(name)
        task.add_argument("--adb", type=Path)
        task.add_argument("--serial")
        task.add_argument("--out", type=Path, required=name == "sample")
        if name == "doctor":
            task.add_argument(
                "--frames", action="store_true", help="在内存验证两张截图，不保存像素"
            )
        else:
            task.add_argument("--package")
            task.add_argument("--hwnd", type=int)
            task.add_argument("--seconds", type=int, default=0)
    cloud = sp.add_parser("deepseek", help="默认仅鉴权查模型")
    cloud.add_argument("--probe", action="store_true", help="付费测试一次随机色块图，不传游戏画面")
    cloud.add_argument("--out", type=Path)
    cloud.add_argument("--key-file", type=Path)
    sp.add_parser("validate").add_argument("--config", type=Path, required=True)
    live = sp.add_parser("run", help="仅限获准测试环境的一次演习")
    live.add_argument("--config", type=Path, required=True)
    live.add_argument("--key-file", type=Path)
    live.add_argument("--study", type=Path, required=True)
    live.add_argument("--slot", required=True)
    live.add_argument(
        "--one-practice",
        action="store_true",
        help="仅在本人已获测试许可、已选择演习、允许发送战斗帧并支付 API 用量时使用",
    )
    a = p.parse_args()
    if getattr(a, "out", None) and a.out.exists():
        p.error("输出已存在，禁止覆盖")
    if a.cmd == "doctor":
        answer = diagnostic(a.adb, a.serial, a.frames)
    elif a.cmd == "sample":
        return sample(vars(a), a.out, a.seconds)
    elif a.cmd == "validate":
        cfg, eye, gate = load_config(a.config)
        return dict(
            ok=True,
            stage=cfg.stage,
            operators=list(eye.icons),
            tiles=eye.tiles,
            grid=eye.geo.grid,
            practice_button=gate.point,
            source=eye.source,
        )
    elif a.cmd == "deepseek":
        client = client_for(a.key_file)
        answer = probe(client=client) if a.probe else Brain("B", client=client).preflight()
    elif a.cmd == "run":
        return run(a.study, a.slot, a.config, a.one_practice, a.key_file)
    if a.out:
        a.out.parent.mkdir(exist_ok=True, parents=True)
        write(a.out, answer)
    return answer


def main():
    try:
        answer = cli()
    except BrainError as exc:
        print(json.dumps(exc.trace, ensure_ascii=False), file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"停止运行。{type(exc).__name__} {exc}", file=sys.stderr)
        return 2
    print(json.dumps(answer, indent=2, ensure_ascii=False))
    return 2 if answer.get("outcome") == "interrupted" or answer.get("ok") is False else 0


if __name__ == "__main__":
    sys.exit(main())
