"""手工标注本地截图。运行 python -m vision.annotate data/frame.png。"""

import argparse
import json
from pathlib import Path

from PIL import Image


def remap(point, source, target):
    """对齐两端像素，拖到画外时仍限制在图内。"""
    return [
        round(max(0, min(x, a - 1)) * (b - 1) / max(a - 1, 1))
        for x, a, b in zip(point, source, target, strict=True)
    ]


def mark(start, end):
    """点击记点，框选含首尾像素。ROI 可直接用 image[y:y+h, x:x+w]。"""
    x, y = start
    u, v = end
    if x == u and y == v:
        return [x, y]
    return [min(x, u), min(y, v), abs(u - x) + 1, abs(v - y) + 1]


def annotate(path):
    import tkinter as tk
    from tkinter import filedialog, messagebox

    from PIL import ImageTk

    with Image.open(path) as src:
        frame = src.convert("RGB")
    root = tk.Tk()
    root.title(f"B 岗标注  ·  {path.name}  ·  {frame.width} × {frame.height}")
    scale = min(
        1,
        root.winfo_screenwidth() * 0.90 / frame.width,
        root.winfo_screenheight() * 0.76 / frame.height,
    )
    size = tuple(max(1, round(n * scale)) for n in frame.size)
    root.resizable(False, False)
    bar = tk.Frame(root, padx=6, pady=6)
    bar.pack(fill="x")
    canvas = tk.Canvas(
        root, width=size[0], height=size[1], highlightthickness=0, cursor="crosshair"
    )
    canvas.pack()
    preview = ImageTk.PhotoImage(frame.resize(size, Image.Resampling.LANCZOS))
    canvas.create_image(0, 0, image=preview, anchor="nw")
    status = tk.StringVar(value="单击记录 [x,y]    拖框记录 [x,y,w,h]    均为原图像素")
    tk.Label(root, textvariable=status, pady=5).pack()
    marks = []
    start = None

    def draw(extra=None):
        canvas.delete("mark")
        for i, item in enumerate(marks + ([extra] if extra else []), 1):
            x, y = remap(item[:2], frame.size, size)
            if len(item) == 2:
                canvas.create_oval(
                    x - 4, y - 4, x + 4, y + 4, outline="#ffda45", width=2, tags="mark"
                )
            else:
                a, b, w, h = item
                u, v = remap((a + w - 1, b + h - 1), frame.size, size)
                canvas.create_rectangle(x, y, u, v, outline="#1bffd4", width=2, tags="mark")
            canvas.create_text(x + 5, y, anchor="w", text=str(i), fill="white", tags="mark")
        latest = extra or (marks[-1] if marks else "无")
        status.set(f"已记录 {len(marks)} 条    当前 {latest}")

    def mouse(event, action):
        nonlocal start
        point = remap((event.x, event.y), size, frame.size)
        if action == "start":
            start = point
        if start is None:
            return
        item = mark(start, point)
        if action == "end":
            marks.append(item)
            start = None
            draw()
        else:
            draw(item)

    def undo():
        if marks:
            marks.pop()
            draw()

    def copy():
        root.clipboard_clear()
        root.clipboard_append(json.dumps(marks))
        status.set(f"已复制 {len(marks)} 条 JSON 标注")

    def save():
        name = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
            initialdir=path.parent,
            initialfile=path.stem + ".marks.json",
        )
        if not name:
            return
        try:
            if Path(name).suffix.lower() != ".json":
                raise ValueError("文件名应以 .json 结尾")
            with Path(name).open("x", encoding="utf-8") as f:
                f.write(json.dumps(marks) + "\n")
        except FileExistsError:
            messagebox.showerror("未写入", "文件已存在，请另选文件名。")
        except (OSError, ValueError) as exc:
            messagebox.showerror("未写入", str(exc))
        else:
            status.set(f"已保存 {len(marks)} 条至 {Path(name).name}")

    for label, key, callback in [
        ("撤销 Ctrl+Z", "z", undo),
        ("复制 JSON Ctrl+C", "c", copy),
        ("另存 JSON Ctrl+S", "s", save),
    ]:
        tk.Button(bar, text=label, command=callback).pack(side="left", padx=4)
        root.bind(f"<Control-{key}>", lambda event, fn=callback: fn())
    canvas.bind("<ButtonPress-1>", lambda event: mouse(event, "start"))
    canvas.bind("<B1-Motion>", lambda event: mouse(event, "drag"))
    canvas.bind("<ButtonRelease-1>", lambda event: mouse(event, "end"))
    root.mainloop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="本地截图路径")
    annotate(parser.parse_args().image)
