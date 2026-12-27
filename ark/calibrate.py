"""本地人工标定向导。仅加载用户指定的原始 PNG，不连接设备或网络。"""

import argparse
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

from PIL import Image

from vision.geometry import LAYERS, VIEWS, Geometry
from vision.images import crop, read_image
from vision.ocr import _glyphs

FACING = ("left", "right", "up", "down")
SCENES = (*VIEWS, "win", "loss")
PRACTICE = ("button", "mode", "stage")
ROI = ("cost", "life", "kills", "bar")
COMPONENTS = ("icon", "card", "cost", "ready")
DEFAULTS = {
    "stage": "",
    "grid": "",
    "max_life": "3",
    "total_enemies": "",
    "drag_px": "140",
    "description": "",
}
FIELDS = {
    "演习确认 · 进入按钮": "practice/button",
    "演习确认 · 演习标记": "practice/mode",
    "演习确认 · 关卡或编队": "practice/stage",
    "开局 · 空战场整帧": "empty",
    **{f"场景锚点 · {k}": f"anchor/{k}" for k in SCENES},
    **{f"固定地形 · {k}": f"landmark/{k}" for k in VIEWS},
    **{
        "读数区 · " + label: "roi/" + k
        for label, k in zip(("部署费", "防线耐久", "已击杀", "干员栏"), ROI, strict=True)
    },
    **{f"数字样本 · {d}": f"digit/{d}" for d in range(10)},
    "地图 · 标定交点": "grid",
    "地图 · 已部署格及朝向": "occupied",
    "地图 · 格心复查（可选）": "check",
    **{
        "干员 · " + label: "operator/" + k
        for label, k in zip(
            ("头像纹理", "整张卡片", "费用数字", "就绪标记"), COMPONENTS, strict=True
        )
    },
}


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _write(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf8")


def _pair(text):
    values = re.split(r"[,，\s]+", text.strip())
    _check(len(values) == 2, "坐标需要两个整数，如 3,2")
    return [int(v) for v in values]


def _offsets(text):
    pairs = [_pair(s) for s in re.split(r"[;；]", text.strip()) if s.strip()]
    _check(
        pairs and len(set(map(tuple, pairs))) == len(pairs),
        "请填写不重复的右向攻击格偏移，如 0,0;1,0",
    )
    return pairs


def _rect(a, b):
    x, y = a
    r, s = b
    return [min(x, r), min(y, s), abs(r - x) + 1, abs(s - y) + 1]


def _inside(rect, size):
    x, y, w, h = rect
    return (
        all(type(v) is int for v in rect)
        and x >= 0
        and y >= 0
        and w > 0
        and h > 0
        and x + w <= size[0]
        and y + h <= size[1]
    )


def _overlap(u, v):
    x, y, w, h = u
    a, b, c, d = v
    return max(x, a) < min(x + w, a + c) and max(y, b) < min(y + h, b + d)


def _capture(root, name):
    path = (root / name).resolve()
    _check(
        not Path(name).is_absolute()
        and path.is_relative_to(root.resolve())
        and path.suffix.lower() == ".png",
        "只允许截图目录内的相对 PNG 路径",
    )
    return path


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sources(root, marks):
    refs = {}
    size = None
    for item in marks.values():
        name = item["image"]
        if name not in refs:
            src = _capture(root, name)
            digest = _hash(src)
            with Image.open(src, formats=["PNG"]) as img:
                _check(
                    not img.is_animated and (size is None or size == list(img.size)),
                    f"截图尺寸不一致或为动图 {name}",
                )
                size = list(img.size)
                img.verify()
            refs[name] = (f"cal/{digest}.png", digest)
        _check(refs[name][1] == item["sha256"], f"图片在标注后变化，请重新标注 {name}")
        if "rect" in item:
            _check(_inside(item["rect"], size), f"矩形越界 {name}")
    _check(bool(size), "尚未标注截图")
    return size, refs


def _card(samples, bar):
    _check(set(samples) == set(COMPONENTS), "每个干员都需要头像、整卡、费用、就绪四项")
    _check(len({s["image"] for s in samples.values()}) == 1, "同一干员四项应取自同一张亮卡图")
    icon = samples["icon"]
    x, y, _, _ = icon["rect"]
    a, b, w, h = samples["card"]["rect"]
    bx, by, bw, bh = bar
    _check(_inside([a - bx, b - by, w, h], [bw, bh]), "整卡必须在干员栏内")
    for k in ("icon", "ready", "cost"):
        i, j, m, n = samples[k]["rect"]
        _check(_inside([i - a, j - b, m, n], [w, h]), f"干员 {k} 必须在整卡内")
    _check(icon["layer"] in LAYERS, "干员层级错误")
    i, j, m, n = samples["cost"]["rect"]
    rx, ry, _, _ = samples["ready"]["rect"]
    return dict(
        icon={"image": icon["image"], "rect": icon["rect"]},
        layer=icon["layer"],
        center=[a + w // 2 - x, b + h // 2 - y],
        cost_rect=[i - x, j - y, m, n],
        ready_offset=[rx - x, ry - y],
        range=_offsets(icon["range"]),
    )


def _practice(samples):
    _check(len({s["image"] for s in samples.values()}) == 1, "三个演习锚点需在同一帧")
    areas = {k: samples[k]["rect"] for k in PRACTICE}
    for i, k in enumerate(PRACTICE):
        for other in PRACTICE[i + 1 :]:
            _check(not _overlap(areas[k], areas[other]), "演习确认的三个矩形不能重叠")
    return {"image": samples["button"]["image"], **areas}


def build(root, draft):
    """从逐项标记计算偏移量、图像引用、投影与最小会话配置。"""
    cfg, marks = draft["settings"], draft["marks"]
    stage = cfg["stage"].strip()
    _check(stage and len(stage) <= 64, "请填写关卡编号")
    grid = _pair(cfg["grid"])
    size, refs = _sources(root, marks)

    def get(key):
        _check(key in marks, "还需标注 " + key)
        raw = marks[key]
        return dict(image=refs[raw["image"]][0], rect=raw["rect"])

    tiles = {k: [] for k in LAYERS}
    occupied = []
    views = {k: {layer: [] for layer in LAYERS} for k in VIEWS}
    groups = {}
    for key, raw in marks.items():
        parts = key.split("/")
        if parts[0] == "grid":
            _, view, layer, uv = parts
            views[view][layer].append(_pair(uv) + raw["pixel"])
        elif parts[0] == "occupied":
            _, layer, xy, direction = parts
            _check(direction in FACING, "部署证据必须指定真实朝向")
            tile = _pair(xy)
            if tile not in tiles[layer]:
                tiles[layer].append(tile)
            occupied.append(dict(tile=tile, direction=direction, image=refs[raw["image"]][0]))
        elif parts[0] == "operator":
            _, name, field = parts
            _check(name.strip(), "干员名不能为空")
            groups.setdefault(name, {})[field] = {**raw, **get(key)}
    _check(
        groups and occupied and "empty" in marks, "至少需要一名干员、一张空场图和一个已部署朝向样本"
    )
    practice = _practice({k: get("practice/" + k) for k in PRACTICE})
    roi = {k: get("roi/" + k)["rect"] for k in ROI}
    operators = {name: _card(samples, roi["bar"]) for name, samples in groups.items()}
    for name, op in operators.items():
        _check(tiles[op["layer"]], f"{name} 没有同层已核对的部署样本")
    first = next(iter(groups))
    ready = get("operator/" + first + "/ready")
    for op in groups.values():
        _check(ready["rect"][2:] == op["ready"]["rect"][2:], "所有就绪标记须共用同样的宽高")
    version = hashlib.sha256(
        json.dumps(draft, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()[:12]
    profile = dict(
        source="capture",
        size=size,
        revision=f"ark-{version}",
        grid=grid,
        description=cfg["description"].strip(),
        references=sorted({v[0] for v in refs.values()}),
        views=views,
        tiles=tiles,
        anchors={k: get("anchor/" + k) for k in SCENES},
        landmarks={k: [get("landmark/" + k)] for k in VIEWS},
        roi=roi,
        digits={str(i): [get("digit/" + str(i))] for i in range(10)},
        operators=operators,
        ready=ready,
        empty=refs[marks["empty"]["image"]][0],
        occupied=occupied,
    )
    geo = Geometry(profile)
    checks = []
    for view in VIEWS:
        for sample in occupied:
            geo.grid_center(geo.calibration_id(view), sample["tile"])
    for k, raw in marks.items():
        if k.startswith("check/"):
            _, view, layer, xy = k.split("/")
            tile = _pair(xy)
            _check(tile in tiles[layer], "复查点需对应同层的已标落点")
            measurement = geo.measure(view, tile, raw["pixel"])
            _check(measurement["passed"], f"{k} 的格心偏差达到 1/4 格，需复查控制点")
            checks.append(
                dict(
                    tile=tile,
                    view=view,
                    layer=layer,
                    observed=raw["pixel"],
                    image=refs[raw["image"]][0],
                    **measurement,
                )
            )
    profile["center_checks"] = checks
    session = dict(
        stage=stage,
        profile="profile.json",
        size=size,
        practice=practice,
        drag_px=int(cfg["drag_px"]),
        max_life=int(cfg["max_life"]),
        total_enemies=int(cfg["total_enemies"]) if cfg["total_enemies"].strip() else None,
    )
    _check(
        0 < session["drag_px"] < min(size)
        and 0 < session["max_life"] <= 99
        and (session["total_enemies"] is None or 0 < session["total_enemies"] <= 9999),
        "拖动长度、耐久或敌人数不合法",
    )
    return profile, session, refs


def verify(folder):
    """调用实际识别器回读所选场景与部署证据。仅验证标定图的内部一致性。"""
    from .live import load_config, points

    session, reader, gate = load_config(folder / "session.json")
    gate.verify(gate.ref)
    cfg = reader.config

    def inspect(name):
        return reader.inspect(folder, dict(view="unknown", image=name, size=cfg["size"]))

    for kind, entry in cfg["anchors"].items():
        state, detail = inspect(entry["image"])
        actual = state["phase"] if detail["view"] == "settlement" else detail["view"]
        _check(actual == kind, f"{kind} 锚点无法区分自身场景，请改选锚点或固定地形")
    state, detail = inspect(cfg["empty"])
    _check(
        state["phase"] == "battle"
        and all(state[k] is not None for k in ("cost", "life", "kills"))
        and not state["occupied"],
        f"开局空场或费用无法确认 {detail['reasons']}",
    )
    for name, op in cfg["operators"].items():
        observed, info = inspect(op["icon"]["image"])
        _check(
            any(c["name"] == name and c["available"] for c in observed["cards"]),
            f"{name} 的亮卡识别未通过，请选费用够用的画面并检查卡片框 {info['reasons']}",
        )
    for ref in cfg["occupied"]:
        points(reader, ref, session.drag_px)
        st, extra = inspect(ref["image"])
        _check(
            st["phase"] == "battle"
            and any(
                x["tile"] == ref["tile"]
                and x["status"] == "occupied"
                and x["direction"] == ref["direction"]
                for x in extra["tiles"]
            ),
            f"无法复核落点 {ref['tile']} 和 {ref['direction']}，检查空场及部署样本",
        )
    return dict(
        source="calibration_only",
        fit_errors=reader.geo.fit_errors,
        center_checks=cfg["center_checks"],
        empty_frame_readings={k: state[k] for k in ("cost", "life", "kills")},
        operator_count=len(cfg["operators"]),
        occupied_count=len(cfg["occupied"]),
    )


def export(root, out, draft, *, confirmed=False):
    _check(confirmed is True, "需要确认标注来源为本人核实过的实际客户端截图")
    _check(not out.exists(), "输出目录已存在，请使用新目录")
    profile, session, refs = build(root, draft)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix="ark-export-") as tmp:
        folder = Path(tmp)
        (folder / "cal").mkdir()
        for src, (name, digest) in refs.items():
            shutil.copyfile(_capture(root, src), folder / name)
            _check(_hash(folder / name) == digest, "复制时图片内容变化")
        _write(folder / "profile.json", profile)
        _write(folder / "session.json", session)
        result = verify(folder)
        _write(folder / "calibration-check.json", result)
        _check(not out.exists(), "输出目录已存在")
        folder.rename(out)
    return result


def _key(field, form):
    if field in ("grid", "check"):
        a, b = _pair(form["xy"])
        return f"{field}/{form['view']}/{form['layer']}/{a},{b}"
    if field == "occupied":
        a, b = _pair(form["xy"])
        return f"occupied/{form['layer']}/{a},{b}/{form['direction']}"
    if field.startswith("operator/"):
        name = form["name"].strip()
        _check(name and "/" not in name, "请输入干员名，不能带 /")
        return f"operator/{name}/{field.split('/')[-1]}"
    return field


def wizard(root, out, progress, draft):
    import tkinter as tk
    from tkinter import messagebox, ttk

    from PIL import ImageTk

    files = sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() == ".png" and p.resolve().is_relative_to(root)
    )
    _check(files, "截图目录中未发现 PNG")
    win = tk.Tk()
    win.title("明日方舟  |  实机标定工作台")
    win.geometry(
        f"{min(win.winfo_screenwidth() - 30, 1450)}x{min(win.winfo_screenheight() - 80, 886)}"
    )
    head = ttk.Frame(win, padding=(12, 9))
    head.pack(fill="x")
    ttk.Label(head, text="标定图").pack(side="left")
    src = ttk.Combobox(head, values=files, state="readonly")
    src.current(0)
    src.pack(side="left", fill="x", expand=True, padx=8)
    content = ttk.Frame(win)
    content.pack(fill="both", expand=True)
    right = ttk.Frame(content, padding=(8, 4, 12, 6))
    right.pack(side="right", fill="y")
    right.columnconfigure(1, weight=1)
    area = ttk.Frame(content)
    area.pack(side="left", fill="both", expand=True)
    area.rowconfigure(0, weight=1)
    area.columnconfigure(0, weight=1)
    canvas = tk.Canvas(area, bg="#142733", highlightthickness=0)
    canvas.grid(row=0, column=0, sticky="nsew")
    hbar = ttk.Scrollbar(area, orient="horizontal", command=canvas.xview)
    vbar = ttk.Scrollbar(area, orient="vertical", command=canvas.yview)
    hbar.grid(row=1, column=0, sticky="ew")
    vbar.grid(row=0, column=1, sticky="ns")
    canvas.configure(xscrollcommand=hbar.set, yscrollcommand=vbar.set)
    status = tk.StringVar(value="拖动框选，交点用单击，整帧用右侧按钮。图片可右键平移。")
    ttk.Label(area, textvariable=status, anchor="w", padding=8).grid(row=2, column=0, sticky="ew")
    marks = draft["marks"]
    fields = {}
    for row, (k, title, choices, ini) in enumerate(
        [
            ("stage", "关卡", None, ""),
            ("grid", "列数,行数", None, ""),
            ("description", "地图说明", None, ""),
            ("max_life", "最大耐久", None, "3"),
            ("total_enemies", "敌人数（可留空）", None, ""),
            ("drag_px", "方向拖动像素", None, "140"),
            ("field", "标注项", list(FIELDS), next(iter(FIELDS))),
            ("view", "交点视角", VIEWS, VIEWS[0]),
            ("layer", "格或干员高度", LAYERS, LAYERS[0]),
            ("xy", "交点或格坐标", None, "0,0"),
            ("direction", "部署后朝向", FACING, FACING[0]),
            ("name", "干员名", None, ""),
            ("range", "右向攻击偏移", None, ""),
        ]
    ):
        ttk.Label(right, text=title).grid(row=row, column=0, sticky="w", pady=3)
        var = fields[k] = tk.StringVar(value=draft["settings"].get(k, ini))
        widget = (
            ttk.Combobox(right, textvariable=var, values=choices, state="readonly", width=26)
            if choices
            else ttk.Entry(right, textvariable=var, width=28)
        )
        widget.grid(row=row, column=1, sticky="ew", pady=3)
    ttk.Label(right, text="格子从 0,0 起。攻击偏移用分号分隔。", foreground="#006f67").grid(
        row=13, columnspan=2, sticky="w"
    )
    controls = ttk.Frame(right)
    controls.grid(row=14, columnspan=2, sticky="ew", pady=3)
    records = tk.Listbox(right, width=42, height=7, exportselection=False)
    records.grid(row=15, columnspan=2, sticky="nsew")
    right.rowconfigure(15, weight=1)
    tail = ttk.Frame(right)
    tail.grid(row=16, columnspan=2, pady=6, sticky="ew")
    view = dict(scale=1, zoom=0, start=None, source=None, photo=None)

    def form():
        return {k: v.get().strip() for k, v in fields.items()}

    def persist():
        draft["settings"] = {k: fields[k].get() for k in DEFAULTS}
        progress.parent.mkdir(parents=True, exist_ok=True)
        tmp = progress.with_suffix(".tmp")
        _write(tmp, draft)
        tmp.replace(progress)
        records.delete(0, "end")
        for key in marks:
            records.insert("end", key)
        records.yview_moveto(1)

    def draw(*_):
        name = src.get()
        if view["source"] != name:
            with Image.open(_capture(root, name), formats=["PNG"]) as img:
                view["image"] = img.convert("RGB")
            view["source"] = name
            canvas.xview_moveto(0)
            canvas.yview_moveto(0)
        im = view["image"]
        s = view["zoom"] or min(
            canvas.winfo_width() / im.width, canvas.winfo_height() / im.height, 1.0
        )
        view["scale"] = s
        w, h = max(1, round(im.width * s)), max(1, round(im.height * s))
        photo = ImageTk.PhotoImage(im.resize((w, h), Image.Resampling.LANCZOS))
        view["photo"] = photo
        canvas.delete("all")
        canvas.configure(scrollregion=(0, 0, w, h))
        canvas.create_image(0, 0, image=photo, anchor="nw")
        for k, v in marks.items():
            if v["image"] != name:
                continue
            if "rect" in v:
                x, y, r, t = v["rect"]
                canvas.create_rectangle(
                    x * s, y * s, (x + r) * s, (y + t) * s, outline="#57f5cf", width=2
                )
            elif "pixel" in v:
                x, y = v["pixel"]
                canvas.create_oval(
                    x * s - 4, y * s - 4, x * s + 4, y * s + 4, outline="#ffc648", width=2
                )
                canvas.create_text(
                    x * s + 6, y * s, text=k.split("/")[-1], fill="#ffc648", anchor="w"
                )
        status.set(
            f"{im.width} × {im.height}    缩放 {s:.0%}    已记录 {len(marks)} 项    右键平移，双击右侧记录定位"
        )

    def display_error(fn):
        def run(*args):
            try:
                return fn(*args)
            except Exception as err:
                messagebox.showerror("请核对标注", str(err), parent=win)

        return run

    def zoom(level):
        view["zoom"] = level
        draw()

    def pos(e):
        x = int(canvas.canvasx(e.x) / view["scale"])
        y = int(canvas.canvasy(e.y) / view["scale"])
        return [x, y]

    def save(a=None, b=None):
        values = form()
        field = FIELDS[values["field"]]
        key = _key(field, values)
        srcpath = _capture(root, src.get())
        item = dict(image=src.get(), sha256=_hash(srcpath))
        if field in ("empty", "occupied"):
            _check(a is None, "整帧项目请按“记录整帧”")
        else:
            _check(a is not None, "交点请单击，其余项目请拖动框选")
            _check(_inside(_rect(a, b), view["image"].size), "请在图片范围内标注")
            if field in ("grid", "check"):
                item["pixel"] = b
            else:
                item["rect"] = _rect(a, b)
                _check(min(item["rect"][2:]) >= 3, "请拖动框选完整区域")
                if field == "operator/icon":
                    _offsets(values["range"])
                    item.update(layer=values["layer"], range=values["range"])
                if field == "operator/ready":
                    prev = next(
                        (v for k, v in marks.items() if k.endswith("/ready") and k != key), None
                    )
                    if prev:
                        item["rect"][2:] = prev["rect"][2:]
                        _check(_inside(item["rect"], view["image"].size), "就绪标记越界")
                if field.startswith("digit/"):
                    _check(
                        len(_glyphs(crop(read_image(root, src.get()), item["rect"]))) == 1,
                        "请框住单个清晰白字，四周保留几像素暗色边距",
                    )
        if key in marks and not messagebox.askyesno(
            "更新", "替换已有标注 " + key + "？", parent=win
        ):
            return
        marks[key] = item
        persist()
        draw()
        if field not in ("occupied", "grid", "check"):
            seq = list(FIELDS)
            fields["field"].set(seq[(seq.index(values["field"]) + 1) % len(seq)])

    def pick():
        _check(records.curselection(), "先选右侧的已有记录")
        return records.get(records.curselection()[0])

    def remove():
        key = pick()
        if messagebox.askyesno("撤销", "移除 " + key + "？", parent=win):
            del marks[key]
            persist()
            draw()

    def locate(event):
        key = pick()
        m = marks[key]
        f = key.split("/")
        field = key
        if f[0] in ("grid", "check"):
            field = f[0]
            for k, v in zip(("view", "layer", "xy"), f[1:], strict=True):
                fields[k].set(v)
        elif f[0] == "occupied":
            field = "occupied"
            for k, v in zip(("layer", "xy", "direction"), f[1:], strict=True):
                fields[k].set(v)
        elif f[0] == "operator":
            field = f"operator/{f[2]}"
            fields["name"].set(f[1])
            ref = marks.get(f"operator/{f[1]}/icon")
            if ref:
                for k in ("layer", "range"):
                    fields[k].set(ref[k])
        fields["field"].set(next(k for k, v in FIELDS.items() if v == field))
        src.set(m["image"])
        draw()

    def press(e):
        view["start"] = pos(e)

    def move(e):
        canvas.delete("preview")
        if view["start"] is not None:
            x, y = view["start"]
            s = view["scale"]
            canvas.create_rectangle(
                x * s,
                y * s,
                canvas.canvasx(e.x),
                canvas.canvasy(e.y),
                outline="#ffc648",
                width=2,
                tags="preview",
            )
        x, y = pos(e)
        status.set(f"原图坐标  {x}, {y}     当前项目　{fields['field'].get()}")

    def release(e):
        a = view["start"]
        view["start"] = None
        canvas.delete("preview")
        if a is not None:
            save(a, pos(e))

    def done():
        persist()
        if messagebox.askyesno(
            "确认标定来源",
            "我已核实所有图片来自同一关卡的真实客户端，均已去除隐私，且未使用合成或留出测试图。继续导出？",
            parent=win,
        ):
            result = export(root, out, draft, confirmed=True)
            messagebox.showinfo(
                "完成",
                f"已通过标定集自检，未进行实机验收。\n{out}\n{result['empty_frame_readings']}",
                parent=win,
            )

    def overlay():
        persist()
        profile, _, _ = build(root, draft)
        geo = Geometry(profile)
        current = form()["view"]
        draw()
        s = view["scale"]
        for layer, tiles in profile["tiles"].items():
            color = "#ffe473" if layer == "high" else "#51e9ed"
            for tile in tiles:
                coords = [v * s for pt in geo.polygon(current, tile) for v in pt]
                x, y = geo.grid_center(geo.calibration_id(current), tile)
                canvas.create_polygon(*coords, fill="", outline=color, width=2)
                canvas.create_text(
                    x * s, y * s, text=f"+ {tile[0]},{tile[1]}", fill=color, anchor="center"
                )
        status.set(f"预览 {current} 视角。青色地面，黄色高台。切换图像恢复原图。")

    def close():
        persist()
        win.destroy()

    for label, level in [("适应", 0), ("原大", 1), ("放大", 2)]:
        ttk.Button(head, text=label, width=6, command=display_error(lambda v=level: zoom(v))).pack(
            side="left"
        )
    for box, label, func in [
        (controls, "记录整帧", save),
        (controls, "删除选项", remove),
        (controls, "保存草稿", persist),
        (tail, "格心预览", overlay),
        (tail, "自检并导出", done),
        (tail, "保存并退出", close),
    ]:
        ttk.Button(box, text=label, command=display_error(func)).pack(side="left", padx=3)
    records.bind("<Double-Button-1>", display_error(locate))
    src.bind("<<ComboboxSelected>>", display_error(draw))
    canvas.bind("<Configure>", display_error(draw))
    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<B1-Motion>", move)
    canvas.bind("<ButtonRelease-1>", display_error(release))
    canvas.bind("<ButtonPress-3>", lambda e: canvas.scan_mark(e.x, e.y))
    canvas.bind("<B3-Motion>", lambda e: canvas.scan_dragto(e.x, e.y, gain=1))
    win.protocol("WM_DELETE_WINDOW", display_error(close))
    persist()
    win.mainloop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="原尺寸 PNG 所在目录")
    parser.add_argument("--out", type=Path, required=True, help="新的标定目录")
    parser.add_argument("--draft", type=Path, help="指定草稿，默认在输出目录旁")
    parser.add_argument("--export", action="store_true", help="无界面，从已有草稿导出")
    parser.add_argument(
        "--confirm-capture", action="store_true", help="确认所标素材为脱敏实机标定图"
    )
    args = parser.parse_args()
    root, out = args.source.resolve(), args.out.resolve()
    progress = args.draft or out.with_name(out.name + ".draft.json")
    try:
        _check(root.is_dir(), "请指定原始截图目录")
        _check(not out.exists(), "输出应为新目录。重做时可用 --draft 选择原草稿")
        draft = (
            json.loads(progress.read_text(encoding="utf-8-sig"))
            if progress.is_file()
            else dict(settings=DEFAULTS.copy(), marks={})
        )
        _check(
            isinstance(draft["marks"], dict) and isinstance(draft["settings"], dict), "草稿格式错误"
        )
        if args.export:
            print(
                json.dumps(
                    export(root, out, draft, confirmed=args.confirm_capture), ensure_ascii=False
                )
            )
        else:
            wizard(root, out, progress, draft)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
