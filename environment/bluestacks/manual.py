"""Interactive pixel calibration. The model never has access to this module."""

import argparse
import base64
import json
from contextlib import closing
from datetime import datetime
from pathlib import Path
from time import sleep

import cv2

from .capture import Window, desktop
from .client import Game, check_reference, choose_window
from .maa_capture import MaaWindow
from .recorder import Recorder


def pick(image, drag, execute):
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("蓝叠  ·  单次操作标定")
    h, w = image.shape[:2]
    ratio = min(1, (root.winfo_screenwidth() - 100) / w, (root.winfo_screenheight() - 220) / h)
    width, height = round(w * ratio), round(h * ratio)
    thumb = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
    photo = tk.PhotoImage(data=base64.b64encode(cv2.imencode(".png", thumb)[1]).decode())
    text = tk.StringVar(value="依次选起点和终点" if drag else "选择一个要点击的点")
    ttk.Label(root, textvariable=text, padding=10).pack()
    canvas = tk.Canvas(root, width=width, height=height, highlightthickness=0, cursor="crosshair")
    canvas.pack()
    canvas.create_image(0, 0, anchor="nw", image=photo)
    points, selected = [], []

    def reset():
        canvas.delete("marker")
        points.clear()
        accept.configure(state="disabled")
        text.set("重新选择")

    def mark(event):
        if len(points) == 1 + drag:
            reset()
        x, y = event.x, event.y
        if not (0 <= x < width and 0 <= y < height):
            return
        points.append([x * w // width, y * h // height])
        canvas.create_oval(x - 7, y - 7, x + 7, y + 7, outline="#00fcd6", width=3, tags="marker")
        if len(points) == 2:
            canvas.create_line(
                points[0][0] * width / w,
                points[0][1] * height / h,
                x,
                y,
                fill="#00fcd6",
                arrow="last",
                width=3,
                tags="marker",
            )
        text.set("截图坐标  " + str(points))
        if len(points) == 1 + drag:
            accept.configure(state="normal")

    def confirm():
        selected.extend(points)
        root.destroy()

    bar = ttk.Frame(root, padding=8)
    bar.pack()
    ttk.Button(bar, text="取消", command=root.destroy).pack(side="left")
    ttk.Button(bar, text="重选", command=reset).pack(side="left")
    accept = ttk.Button(
        bar,
        text="确认后 5 秒内切回蓝叠，执行一次" if execute else "仅保存预览",
        command=confirm,
        state="disabled",
    )
    accept.pack(side="left")
    canvas.bind("<Button-1>", mark)
    root.bind("<Escape>", lambda _: root.destroy())
    root.lift()
    root.mainloop()
    return selected


def manual(args):
    wid = choose_window(args.window)
    path = Path("runs") / datetime.now().strftime("manual-%Y%m%d-%H%M%S-%f")
    backend = MaaWindow if args.backend == "maa" else Window
    with closing(backend(wid, args.crop)) as win:
        print("请在 5 秒内切回无遮挡的蓝叠横屏游戏窗口。", flush=True)
        sleep(5)
        before = win.grab()
        if abs(before.shape[1] / before.shape[0] - 16 / 9) > 0.03:
            raise RuntimeError("请检查横屏比例和 --crop")
        points = pick(before, args.action == "drag", args.execute)
        if not points:
            return
        positions = [desktop(win.rect, win.scale, p) for p in points]
        path.mkdir(parents=True)
        plan = dict(
            window=wid,
            rect=win.rect,
            size=win.scale,
            points=points,
            desktop=positions,
            action=args.action,
            backend=args.backend,
            execute=args.execute,
        )
        (path / "plan.json").write_text(json.dumps(plan, indent=2))
        preview = before.copy()
        for point in points:
            cv2.circle(preview, point, 12, (0, 240, 255), 3)
        if len(points) == 2:
            cv2.arrowedLine(preview, *points, (0, 240, 255), 3)
        if not cv2.imwrite(str(path / "preview.png"), preview):
            raise OSError("preview write failed")
        print(path, flush=True)
        if not args.execute:
            return
        sleep(5)
        with Recorder(win, path / "trace") as rec:
            try:
                client = Game(rec, armed=True)
                frame = client.observe()
                now = client.reference
                check_reference(before, now, points)
                if args.action == "drag":
                    receipt = client.drag(frame["frame_id"], *points, duration_ms=args.duration)
                elif args.action == "start":
                    receipt = client.start_once(frame["frame_id"], points[0])
                else:
                    receipt = client.click(frame["frame_id"], points[0])
                print(receipt)
            except Exception as exc:
                rec.log("abort", reason=str(exc))
                raise


def main():
    p = argparse.ArgumentParser(description="蓝叠单次截图选点。默认只预览，不执行。")
    p.add_argument("action", choices=["click", "drag", "start"])
    p.add_argument("--window", type=int)
    p.add_argument("--backend", choices=["quartz", "maa"], default="quartz")
    p.add_argument(
        "--crop", nargs=4, type=int, default=[0, 32, 32, 0], metavar=("L", "T", "R", "B")
    )
    p.add_argument("--duration", type=int, default=350, help="拖动毫秒数，100 到 1500")
    p.add_argument("--execute", action="store_true", help="人工选点确认后只执行一次")
    args = p.parse_args()
    if not 100 <= args.duration <= 1500:
        p.error("duration must be 100..1500")
    manual(args)


if __name__ == "__main__":
    main()
