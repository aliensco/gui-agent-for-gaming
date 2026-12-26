"""python -m agents.play --help"""

import argparse
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from threading import Thread
from time import sleep

from .budget import BudgetExceeded
from .deepseek_client import APIError, DeepSeek
from .gui_planner import play


def monitor(rec):
    """Latch focus loss and Esc even while a request is in flight."""
    while not rec.stop.wait(0.1):
        try:
            rec.window.guard()
        except Exception as exc:
            rec.stop.set()
            rec.log("guard_stop", reason=type(exc).__name__)
            return


def main(argv=None):
    from environment.bluestacks.platform_io import (
        DEFAULT_CROP,
        available,
        choose_window,
        window_type,
    )

    p = argparse.ArgumentParser(description="BlueStacks 单帧视觉联调。默认只保存本地预览。")
    p.add_argument("--list", action="store_true", help="列出可见蓝叠窗口号和区域")
    p.add_argument("--window", type=int)
    p.add_argument("--crop", type=int, nargs=4, default=DEFAULT_CROP, metavar=("L", "T", "R", "B"))
    p.add_argument("--delay", type=float, default=5)
    p.add_argument("--steps", type=int, default=8, help="模型调用次数上限 1–30")
    p.add_argument("--ttl-ms", type=int, default=15000)
    p.add_argument(
        "--deepseek", action="store_true", help="将战场预览发给 DeepSeek（付费），默认只预览动作"
    )
    p.add_argument("--execute", action="store_true", help="允许发送真实点击、拖动，需要 --deepseek")
    args = p.parse_args(argv)
    if args.execute and not args.deepseek:
        p.error("--execute requires --deepseek")
    if not (1 <= args.steps <= 30 and 0 <= args.delay <= 60 and 100 <= args.ttl_ms <= 60000):
        p.error("invalid steps, delay or ttl")
    if args.list:
        print(available())
        return
    from environment.bluestacks.agent import GUI
    from environment.bluestacks.client import Game
    from environment.bluestacks.recorder import Recorder

    wid = choose_window(args.window)
    client = None
    if args.deepseek:
        client = DeepSeek("deepseek-flash", min(20, args.ttl_ms / 1000))
        client.preflight()
    folder = Path("runs") / "gui" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    print(
        f"窗口 {wid}，{args.delay} 秒内切回战斗画面。按住 Esc 停止。上传={args.deepseek} 鼠标={args.execute}",
        flush=True,
    )
    sleep(args.delay)
    with closing(window_type()(wid, args.crop)) as win:
        win.guard()
        rec = Recorder(win, folder)
        gui = GUI(Game(rec, armed=args.execute, max_age_ms=args.ttl_ms))
        rec.log(
            "session",
            window=wid,
            crop=args.crop,
            execute=args.execute,
            steps=args.steps,
            deepseek=args.deepseek,
        )
        watcher = Thread(target=monitor, args=(rec,), daemon=True)
        watcher.start()
        try:
            if client is None:
                print(rec.frame("local_preview"))
                return
            reason = play(gui, client, steps=args.steps)
            rec.log("end", reason=reason)
            print("停止原因", reason)
            if reason not in {"limit", "preview", "model_stop", "result", "limit_unverified"}:
                raise SystemExit(1)
        finally:
            rec.stop.set()
            watcher.join(timeout=1)
            if rec.video is not None:
                rec.video.release()
            print("记录", folder)
            if client is not None:
                amount, pending = client.budget.totals()
                print(f"本机累计含预留 {amount / 1e6:.6f} / 100 元，未结算 {pending} 笔")


if __name__ == "__main__":
    try:
        main()
    except (APIError, BudgetExceeded, RuntimeError, OSError, ValueError, ImportError) as exc:
        print(f"停止：{exc}", file=sys.stderr)
        sys.exit(1)
