"""第二轮候选地图的静态 720P 先验。无网络、设备、模型或试验登记副作用。

资料只取 MaaResource 的 Arknights-Tile-Pos 地形、门、部署类型与双视角。
原始链接由 source_url(stage) 给出。坐标原点为左上，x 向右，y 向下。
道路连通表示静态结构，不表示真实进攻路径、难度、波次或出场顺序。
本模块与 transfer_map 接口相同，但不会自动修改它的地图、相机或全局变量。
"""

import argparse
import json
import math
from pathlib import Path

# 只按地形选取一组候选。关卡与实际难度必须在试验前另行核实。
SUGGESTED = {"train": "3-1", "transfer": "2-5", "holdout": "3-2"}

_STANDARD = ((0, -4.81, -7.76), (0.5975098586953793, -5.31, -8.642108163374733))
_TALL = ((0, -5.08, -8.04), (0.6461313484421196, -5.58, -8.917854334218152))
_WIDE = ((0, -5.6, -8.92), (0.7989417447890186, -6.1, -9.784485156868895))
NAMES = {
    "2-2": "兵不接刃",
    "2-3": "无罪推定",
    "2-4": "企鹅物流",
    "2-5": "高空坠物",
    "2-6": "握紧扶手",
    "2-7": "注意卫生",
    "2-8": "不做约定",
    "2-9": "操作暗箱",
    "2-10": "病入膏肓",
    "3-1": "会合",
    "3-2": "记忆",
    "3-3": "回旋",
    "3-4": "龟裂",
    "3-5": "呼叫",
    "3-6": "决定",
    "3-7": "轰鸣",
    "3-8": "黄昏",
}
VIEWS = {
    "2-2": _STANDARD,
    "2-3": _TALL,
    "2-4": _STANDARD,
    "2-5": _TALL,
    "2-6": _WIDE,
    "2-7": _WIDE,
    "2-8": _WIDE,
    "2-9": _STANDARD,
    "2-10": _WIDE,
    "3-1": _STANDARD,
    "3-2": _TALL,
    "3-3": _TALL,
    "3-4": _TALL,
    "3-5": _TALL,
    "3-6": _STANDARD,
    "3-7": _TALL,
    "3-8": _TALL,
}

# R 常规红门，B 蓝门，A 空中起点，# 禁止，_ 地板，o 空洞。
# 地面 . 道路、+ 栅栏、C 箱位、h 治疗、g 草丛、d 防御、f 推力。
# 高台 ^ 普通、O 推荐位、Z 特殊高台、G 草丛、D 防御、F 推力。
TERRAIN = {
    "2-2": (
        "###########",
        "R.......^^#",
        "#.^^^^..._#",
        "#.^R..^...B",
        "#.^^..^..^#",
        "#.....^.###",
        "#######R###",
    ),
    "2-3": (
        "###########",
        "R........^#",
        "###.^.##.^#",
        "#...^C##.^#",
        "#.^.CB...^#",
        "#.^^#.#####",
        "#.........R",
        "###########",
    ),
    "2-4": (
        "#########",
        "R__^^#^##",
        "#_.....^#",
        "#.^_.^._#",
        "#.^#.#^.#",
        "#.^^.__R#",
        "#B#######",
    ),
    "2-5": (
        "##########",
        "R.......O#",
        "#.^^.##._B",
        "R....##_^#",
        "#.#^.##__B",
        "#..^.^^.^#",
        "R.......^#",
        "##########",
    ),
    "2-6": (
        "#RR########",
        "#..#^_.._.#",
        "#..#^.^^^.B",
        "#.___.._..#",
        "#.___.._..#",
        "#..#^.^^^.B",
        "#..#^_.._.#",
        "#RR########",
    ),
    "2-7": (
        "ooooo###R##",
        "ooooo....##",
        "ooooo....^#",
        "#B....#.^##",
        "#^+^#.^.^^#",
        "##+^^....B#",
        "#R....#.^^#",
        "###########",
    ),
    "2-8": (
        "oR#R####BBo",
        "o_#.Z#^^..o",
        "o_#.Z#^^..o",
        "o_#.......o",
        "o_Z#^^#F+fo",
        "o_______..o",
        "ooooooooooo",
    ),
    "2-9": (
        "ooooooooooo",
        "o...._....o",
        "o..#^_^#..o",
        "o.#Z#B#Z#.o",
        "o..#^_^#..o",
        "o...._....o",
        "ooooooooooo",
    ),
    "2-10": (
        "#A#########",
        "#...h##h..R",
        "R.^^.##.^##",
        "#.^^.#..###",
        "#.__h#....R",
        "#.^^.Bh...#",
        "#.^^.#^^^^#",
        "#R#########",
    ),
    "3-1": (
        "###########",
        "###^#^#^#^#",
        "R..G.G.G..B",
        "R.........B",
        "R...G.G...B",
        "####^#^##^#",
        "###########",
    ),
    "3-2": (
        "######B####",
        "R..#.....^#",
        "##.#^.^^..B",
        "#^.......+#",
        "#^..^G.^.G#",
        "#^.....^.##",
        "##.##^...##",
        "##R########",
    ),
    "3-3": (
        "#########R#",
        "B..#^.o...#",
        "R..##...GgA",
        "#G....o.^o#",
        "#G.oo.o.^o#",
        "#^goo.o.^.#",
        "R.....o...B",
        "###########",
    ),
    "3-4": (
        "####BB####",
        "#G#^..^#G#",
        "#.^^..^^.#",
        "R........R",
        "#^G#..#G^#",
        "#^^#..#^^#",
        "R........R",
        "####RR####",
    ),
    "3-5": (
        "###########",
        "B...^^..^.R",
        "#^...G....#",
        "#.........#",
        "#..^...^^.#",
        "#.^G...G..#",
        "R....^....R",
        "###########",
    ),
    "3-6": (
        "#########",
        "R._._._.#",
        "#^^^^^#_#",
        "#._._._.R",
        "#_#^^^^^#",
        "R._._._.B",
        "#########",
    ),
    "3-7": (
        "###R########",
        "#^....___._R",
        "#.....^.^#_#",
        "#..#..#_#^.#",
        "#.....#_.._#",
        "#^....^#B#.R",
        "#^^^..__.._#",
        "############",
    ),
    "3-8": (
        "###########",
        "##^_....^D#",
        "#^__...d.^#",
        "R___#D^...B",
        "R___#D^...B",
        "#^__...d.^#",
        "##^_....^D#",
        "###########",
    ),
}

# 这些坐标有 isStart 标记，但格子是普通道路、空洞或地板，不能假定可见红门。
AUXILIARY_STARTS = {
    "2-5": (
        (5, 1),
        (3, 3),
        (2, 5),
        (5, 6),
    ),
    "2-6": (
        (5, 1),
        (6, 1),
        (2, 3),
        (5, 3),
        (6, 3),
        (2, 4),
        (5, 4),
        (6, 4),
        (5, 6),
        (6, 6),
    ),
    "2-7": (
        (0, 0),
        (5, 1),
        (5, 2),
        (6, 2),
        (5, 4),
        (7, 4),
        (5, 5),
        (7, 6),
    ),
    "2-8": (
        (0, 1),
        (0, 2),
        (0, 3),
        (4, 3),
        (9, 3),
        (10, 3),
    ),
    "2-9": (
        (0, 0),
        (10, 0),
        (1, 1),
        (9, 1),
        (1, 2),
        (9, 2),
        (0, 3),
        (10, 3),
        (1, 4),
        (9, 4),
        (1, 5),
        (9, 5),
        (0, 6),
        (10, 6),
    ),
}


def _find(stage, symbol):
    return tuple(
        (x, y) for y, row in enumerate(TERRAIN[stage]) for x, ch in enumerate(row) if ch == symbol
    )


# (宽度, 蓝门坐标元组, 常规红门坐标元组)。2-9 没有可用红门。
MAPS = {s: (len(rows[0]), _find(s, "B"), _find(s, "R")) for s, rows in TERRAIN.items()}
AIR_STARTS = {s: _find(s, "A") for s in TERRAIN if _find(s, "A")}


def _doors(tiles):
    return "、".join(f"({x},{y})" for x, y in tiles) or "无"


def _describe(stage, roads):
    _, blue, red = MAPS[stage]
    return f"蓝门{_doors(blue)}，常规红门{_doors(red)}。{roads}"


# 每项为地面候选、高台候选、静态描述。候选以坐标排列，无操作顺序。
EXTRA_SITES = {
    "2-2": (
        [(1, 1, "left"), (4, 3, "left"), (6, 2, "up"), (7, 2, "left"), (7, 3, "left"), (7, 4, "down")],
        [(2, 2, "left"), (4, 2, "down"), (5, 2, "right"), (6, 3, "right"), (6, 4, "right")],
        _describe(
            "2-2", "多路汇向单蓝门。上方横道、中部折路与下方纵道都连向右侧，近蓝侧通道比入口侧宽。"
        ),
    ),
    "2-3": (
        [(3, 1, "left"), (3, 3, "down"), (5, 2, "up"), (5, 5, "down"), (7, 4, "right")],
        [(2, 4, "up"), (3, 5, "up"), (4, 2, "left"), (4, 3, "right")],
        _describe(
            "2-3", "多路围绕中央单蓝门。上、下横道经左侧多处分叉连向中间，蓝门上下左右均有连通格。"
        ),
    ),
    "2-4": (
        [(1, 3, "up"), (1, 5, "up"), (2, 2, "right"), (4, 2, "down"), (4, 5, "right")],
        [(2, 3, "left"), (2, 4, "left"), (2, 5, "left"), (5, 3, "right"), (6, 4, "up")],
        _describe(
            "2-4",
            "单蓝门前为左侧纵道。左上入口与右下入口之间有中、右两处纵向连接，内侧可以横向绕行。",
        ),
    ),
    "2-5": (
        [(1, 3, "left"), (2, 1, "left"), (4, 3, "left"), (4, 5, "down"), (7, 2, "down")],
        [(2, 2, "left"), (3, 2, "right"), (3, 4, "right"), (5, 5, "left"), (6, 5, "right")],
        _describe(
            "2-5",
            "多路双蓝门。左侧三处入口，上、下横道与中间纵道相连，右侧末段有多格不可部署的地板。",
        ),
    ),
    "2-6": (
        [(1, 2, "up"), (1, 5, "down"), (5, 3, "left"), (8, 3, "left"), (8, 4, "left")],
        [(4, 2, "down"), (4, 5, "up"), (6, 2, "down"), (7, 5, "up"), (8, 2, "down")],
        _describe(
            "2-6", "多路双蓝门。左上、左下各两处入口，经中间两行通道连向右侧，上下另有侧道。"
        ),
    ),
    "2-7": (
        [(2, 3, "right"), (3, 3, "right"), (5, 3, "up"), (7, 3, "up"), (8, 5, "left")],
        [(1, 4, "right"), (3, 4, "up"), (4, 5, "right"), (6, 4, "down"), (8, 3, "left")],
        _describe(
            "2-7", "多路双蓝门。左上成片空洞，中上两列纵道连向左侧横道和右下横道，左下另有入口。"
        ),
    ),
    "2-8": (
        [(3, 2, "up"), (3, 3, "up"), (6, 3, "left"), (8, 1, "down"), (8, 2, "down")],
        [(4, 4, "up"), (5, 4, "up"), (6, 2, "down"), (7, 2, "down")],
        _describe(
            "2-8", "双路双蓝门。左侧入口分别通向下侧不可部署地板和中间横道，右上两列道路靠近蓝门。"
        ),
    ),
    "2-9": (
        [(3, 1, "left"), (4, 1, "left"), (4, 5, "left"), (6, 5, "right"), (7, 1, "right")],
        [(4, 2, "up"), (4, 4, "down"), (6, 2, "up"), (6, 4, "down")],
        _describe(
            "2-9", "上下两支通往中央单蓝门，两侧有纵向连接。中列靠近蓝门均为不可部署的地板。"
        ),
    ),
    "2-10": (
        [(1, 2, "left"), (1, 5, "down"), (4, 3, "up"), (6, 4, "right"), (6, 5, "right")],
        [(2, 2, "left"), (2, 5, "up"), (3, 3, "right"), (3, 5, "right"), (8, 2, "left")],
        _describe(
            "2-10", "左右分路至下中部单蓝门，左路有多个纵向连接，右路横向连通，上方另有空中入口。"
        ),
    ),
    "3-1": (
        [(2, 2, "left"), (2, 4, "left"), (7, 3, "left"), (7, 4, "up"), (8, 2, "down")],
        [(3, 2, "left"), (4, 4, "left"), (5, 2, "left"), (6, 4, "left"), (7, 2, "left")],
        _describe(
            "3-1",
            "多路三蓝门。左侧三红门与右侧三蓝门相对，中排连续，上下两排间隔高台，可从中排分流。",
        ),
    ),
    "3-2": (
        [(2, 1, "left"), (2, 5, "down"), (5, 3, "left"), (6, 1, "left"), (8, 2, "down")],
        [(1, 3, "right"), (4, 2, "down"), (5, 4, "up"), (6, 2, "down"), (7, 4, "left")],
        _describe(
            "3-2",
            "多路双蓝门。左上和下部入口经左侧纵道接入中间横道，右上路口可向上或向右连至蓝门。",
        ),
    ),
    "3-3": (
        [(1, 1, "down"), (2, 2, "left"), (2, 3, "down"), (5, 2, "right"), (7, 3, "up")],
        [(1, 3, "right"), (1, 4, "right"), (1, 5, "right"), (4, 1, "right"), (8, 3, "left")],
        _describe(
            "3-3", "多路双蓝门。左上和右下各有蓝门，中段有多列空洞，左右区域经上中部横道连通。"
        ),
    ),
    "3-4": (
        [(2, 3, "left"), (4, 2, "down"), (4, 4, "down"), (5, 2, "down"), (7, 3, "right")],
        [(2, 4, "up"), (3, 1, "right"), (3, 2, "down"), (6, 2, "down"), (7, 4, "up")],
        _describe("3-4", "多路双蓝门。左右两层横道与中间两列纵道交叉，六处红门分布于左右和底边。"),
    ),
    "3-5": (
        [(1, 3, "down"), (1, 4, "down"), (2, 1, "right"), (5, 3, "right"), (6, 2, "right")],
        [(1, 2, "down"), (3, 4, "left"), (4, 1, "down"), (5, 2, "right"), (7, 4, "up")],
        _describe(
            "3-5", "多路单蓝门。右上、左下和右下三入口通向中部宽路，靠左上的纵道和横道与蓝门相邻。"
        ),
    ),
    "3-6": (
        [(1, 1, "left"), (1, 5, "left"), (3, 3, "right"), (5, 1, "left"), (5, 5, "left")],
        [(2, 2, "up"), (3, 4, "down"), (4, 2, "up"), (5, 2, "down"), (5, 4, "down")],
        _describe(
            "3-6", "多路汇向单蓝门。三条横道由交错的纵向拐角相接，右下蓝门仅与下方横道连通。"
        ),
    ),
    "3-7": (
        [(2, 2, "up"), (3, 1, "up"), (5, 3, "up"), (5, 4, "down"), (8, 4, "right")],
        [(1, 1, "right"), (1, 5, "right"), (6, 2, "left"), (6, 5, "left"), (8, 2, "left")],
        _describe(
            "3-7",
            "多路单蓝门。左半区为大片连通道路，右侧折线多为不可部署的地板，蓝门位于右下内侧。",
        ),
    ),
    "3-8": (
        [(4, 1, "left"), (4, 5, "left"), (7, 2, "left"), (7, 3, "up"), (7, 4, "down")],
        [(1, 2, "right"), (1, 5, "right"), (5, 3, "up"), (5, 4, "down"), (6, 3, "right")],
        _describe(
            "3-8",
            "上下双路双蓝门。左侧两入口附近为不可部署的地板，路线绕过中央障碍，经右侧连通区域接近蓝门。",
        ),
    ),
}

# 风险说明不注入模型提示，供人工选关时复核。
NOTES = {
    "2-2": "靠右路口接近选向框的横向裁切区，候选退到中右部。",
    "2-3": "蓝门相邻两格是特殊箱位，候选避开这两格。若关卡要求额外操作，当前部署模块不处理。",
    "2-4": "蓝门在底行，部分区域可能被卡栏遮挡。",
    "2-5": "两条右侧末段有不可部署地板，底行部署会使生命条落入卡栏。",
    "2-6": "红门在顶底两行，部分可能被界面遮挡。标记为起点的普通道路或地板不算红门。",
    "2-7": "左侧栅栏格的实际通行性须由画面确认，候选不含栅栏。",
    "2-8": "红蓝门都在首行，存在遮挡风险。候选避开特殊高台与围栏。",
    "2-9": "没有 tile_start 红门，不能满足原红蓝双锚条件。仅作静态比较，禁止以起点标记代替红门。",
    "2-10": "入口包含空中起点，静态道路不代表空中路径。",
    "3-1": "本组高台候选均为高位草丛。中、下通道只取至 x=7，避免选向框横向裁切。",
    "3-2": "顶端蓝门可能受遮挡，另有右边蓝门。下红门在底边，另有左侧红门。",
    "3-3": "空中入口和空洞不能据此推算行进路线。右下蓝门前格靠近屏幕边缘，不纳入候选。",
    "3-4": "两个蓝门均在顶边，普通视角中心约 y=60，识别风险较高。",
    "3-5": "宽道路含多个并行可选格，仅凭静态地形不能判定敌人经过哪一格。",
    "3-6": "横道中的地板不可部署，右下最靠门格可能截断选向框。",
    "3-7": "右侧地板和狭窄通道限制落点，靠门候选有限。",
    "3-8": "两个候选高台为特殊防御格，不可将其效果等同于普通高台。",
}

# 每关举一对地面格说明两种空间规则的潜在取舍。左为入口或分叉，右为近蓝防线。
# 只在命令行说明中使用，不作为模型输入或操作顺序，不假定 P1/P2 实际选中这些位置。
TRADEOFFS = {
    "2-2": ((4, 3), (7, 2)),
    "2-3": ((3, 1), (5, 5)),
    "2-4": ((2, 2), (1, 5)),
    "2-5": ((4, 3), (7, 2)),
    "2-6": ((1, 2), (8, 3)),
    "2-7": ((5, 3), (2, 3)),
    "2-8": ((3, 3), (8, 1)),
    "2-9": ((3, 1), (4, 1)),
    "2-10": ((1, 2), (6, 5)),
    "3-1": ((2, 2), (8, 2)),
    "3-2": ((2, 1), (6, 1)),
    "3-3": ((5, 2), (1, 1)),
    "3-4": ((2, 3), (4, 2)),
    "3-5": ((6, 2), (2, 1)),
    "3-6": ((3, 3), (5, 5)),
    "3-7": ((3, 1), (8, 4)),
    "3-8": ((4, 1), (7, 3)),
}

_VECTOR = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}


def source_url(stage):
    """仅返回 MAA 原始地形链接。运行和验证均不会主动请求网络。"""
    if stage not in MAPS:
        raise ValueError("未登记的第二轮关卡")
    tag = "-".join(i.zfill(2) for i in stage.split("-"))
    return (
        "https://raw.githubusercontent.com/MaaAssistantArknights/MaaResource/"
        f"main/resource/Arknights-Tile-Pos/main_{tag}-obt-main-level_main_{tag}.json"
    )


def center(stage, x, y, side=False, high=False):
    """普通视角或拖动视角的理论格心。高度和相机均取该关静态值。"""
    if stage not in MAPS:
        raise ValueError("未登记的第二轮关卡")
    w, h = MAPS[stage][0], len(TERRAIN[stage])
    if not (0 <= x < w and 0 <= y < h):
        raise ValueError("坐标不在此关地图内")
    cx, cy, cz = VIEWS[stage][bool(side)]
    X, Y, Z = x - (w - 1) / 2 - cx, (h - 1) / 2 - y - cy, -0.4 * int(high) - cz
    angle = math.radians(10 if side else 0)
    u = X * math.cos(angle) + Z * math.sin(angle)
    z = Z * math.cos(angle) - X * math.sin(angle)
    depth = (Y + math.sqrt(3) * z) / 2
    focal = 360 / math.tan(math.radians(20))
    return round(640 + focal * u / depth), round(360 - focal * (math.sqrt(3) * Y - z) / (2 * depth))


def anchors(stage, im):
    """沿用第一轮红蓝双锚条件。它仅检查颜色，不足以单独识别关卡。"""
    from ark.transfer_map import _image

    _image(im)
    if stage not in MAPS:
        raise ValueError("未登记的第二轮关卡")
    _, blue, red = MAPS[stage]

    def count(tile, side, is_red):
        x, y = center(stage, *tile, side=side)
        left, right = max(0, x - 83), min(1280, x + 84)
        top, bottom = max(75, y - 109), min(587, y + 57)
        if left >= right or top >= bottom:
            return 0
        b, g, r = im[top:bottom, left:right].astype("int16").transpose(2, 0, 1)
        if is_red:
            return int(((r > 100) & (r > g + 45) & (r > b + 40)).sum())
        return int(((b > 105) & (b > r + 55) & (g > r + 18)).sum())

    def inspect(side):
        b = [count(t, side, False) for t in blue]
        r = [count(t, side, True) for t in red]
        ok = max(b, default=0) > 140 and max(r, default=0) > 140
        return dict(map_ok=ok, blue=b, red=r, side=side)

    normal = inspect(False)
    if normal["map_ok"] or not red:
        return normal
    tilted = inspect(True)
    return tilted if tilted["map_ok"] else normal


def locate(stage, im, tile, high):
    """第一轮生命条判据的待验证迁移。仍须与部署前图、手牌及余位一起核实。"""
    import cv2
    import numpy as np

    from ark.transfer_map import _image

    _image(im)
    if isinstance(tile, str):
        tile = tuple(map(int, tile.split(",")))
    x, y = center(stage, *tile, high=high)
    y += 36
    left, right = max(0, x - 80), min(x + 81, 1280)
    top, bottom = max(75, y - 30), min(y + 31, 588)
    if left >= right or top >= bottom:
        return False
    mask = cv2.inRange(im[top:bottom, left:right], (205, 162, 80), (251, 216, 142))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, 17), np.uint8))
    stats = cv2.connectedComponentsWithStats(mask, connectivity=8)[2]
    for a, b, w, h, area in stats[1:].tolist():
        if 25 <= w <= 100 and 2 <= h <= 8 and area >= 0.8 * w * h:
            if abs(left + a + (w - 1) / 2 - x) <= 24 and abs(top + b + (h - 1) / 2 - y) <= 24:
                return True
    return False


def _verify_source(stage, source):
    """可选地对照本机已有的原始 Tile Pos 文件。仅访问静态地形字段。"""
    rows = TERRAIN[stage]
    if (
        source["code"] != stage
        or source["width"] != len(rows[0])
        or source["height"] != len(rows)
        or tuple(map(tuple, source["view"])) != VIEWS[stage]
    ):
        raise ValueError(f"{stage} 的相机、尺寸或编号不一致")
    symbol = {
        "tile_start": "R",
        "tile_end": "B",
        "tile_flystart": "A",
        "tile_forbidden": "#",
        "tile_floor": "_",
        "tile_hole": "o",
        "tile_road": ".",
        "tile_fence": "+",
        "tile_rcm_crate": "C",
        "tile_healing": "h",
        "tile_wall": "^",
        "tile_rcm_operator": "O",
        "tile_gazebo": "Z",
        "tile_grass": "g",
        "tile_defup": "d",
        "tile_bigforce": "f",
    }
    extra = []
    for y, (row, ref) in enumerate(zip(rows, source["tiles"], strict=True)):
        for x, (mark, t) in enumerate(zip(row, ref, strict=True)):
            key = symbol.get(t["tileKey"])
            if key in ("g", "d", "f") and t["heightType"]:
                key = key.upper()
            ground = mark in ".+Chgdf"
            high = mark in "^OZGDF"
            if (
                mark != key
                or t["buildableType"] != int(ground) + 2 * int(high)
                or (mark != "#" and t["heightType"] != int(high or mark == "A"))
                or (mark in "RA" and not t["isStart"])
                or (mark == "B") != t["isEnd"]
            ):
                raise ValueError(f"{stage} 地格不一致 ({x},{y})")
            if t["isStart"] and mark not in "RA":
                extra.append((x, y))
    if tuple(extra) != AUXILIARY_STARTS.get(stage, ()):
        raise ValueError(f"{stage} 额外起点标记不一致")


# The public 2-2 ticket includes this junction. Its left neighbour is high
# ground. Preserve the actual direction, but never count it as a front road.
BLOCK_ONLY = frozenset({("2-2", 7, 3, "left")})


def faces_road(stage, x, y, direction):
    grid = TERRAIN[stage]
    dx, dy = _VECTOR[direction]
    u, v = x + dx, y + dy
    return 0 <= v < len(grid) and 0 <= u < len(grid[v]) and grid[v][u] in ".R_hgdf+C"


def validate(stage, source=None):
    """检查地形、方向、手势边界和反馈位置，保留登记的原地阻挡位。"""
    if stage not in MAPS:
        raise ValueError("未登记的第二轮关卡")
    rows = TERRAIN[stage]
    if any(len(r) != MAPS[stage][0] for r in rows):
        raise ValueError("地图行长度不一致")
    if source is not None:
        _verify_source(stage, source)
    seen = set()
    for high, sites in enumerate(EXTRA_SITES[stage][:2]):
        # The frozen 2-2 profile has three approaches and three guard positions.
        if stage == "2-2" and not high:
            if len(sites) != 6:
                raise ValueError("2-2 登记的六个地面候选不完整")
        elif not 3 <= len(sites) <= 5:
            raise ValueError("地面或高台候选数不在 3–5 之间")
        for x, y, direction in sites:
            nx, ny = center(stage, x, y, high=high)
            u, v = center(stage, x, y, side=True, high=high)
            dx, dy = _VECTOR[direction]
            block = (stage, x, y, direction) in BLOCK_ONLY
            if block and (high or rows[y][x - 1] != "^" or rows[y - 1][x] != "." or rows[y + 1][x] != "."):
                raise ValueError("阻挡位的横向高台或纵向通道有变化")
            if not (
                (x, y) not in seen
                and rows[y][x] in ("^GD" if high else ".hgd")
                and 0 <= x + dx < len(rows[y])
                and 0 <= y + dy < len(rows)
                and (block or faces_road(stage, x, y, direction))
                and 80 <= nx < 1200
                and 96 <= ny <= 543
                and 275 <= u <= 1020
                and 100 <= v <= 565
                and 0 <= u + 165 * dx < 1280
                and 0 <= v + 165 * dy < 720
            ):
                raise ValueError(f"{stage} 候选未通过静态检查 ({x},{y},{direction})")
            seen.add((x, y))
    return len(seen)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stages", nargs="*", help="关卡编号，默认检查全部")
    parser.add_argument("--tile-root", type=Path, help="可选的本地 Arknights-Tile-Pos 目录")
    parser.add_argument("--grid", action="store_true", help="列出字符地形")
    parser.add_argument("--pixels", action="store_true", help="加列普通视角和侧视角格心")
    args = parser.parse_args()
    arrows = {"left": "←", "right": "→", "up": "↑", "down": "↓"}
    for stage in args.stages or MAPS:
        url = source_url(stage)
        raw = None
        if args.tile_root:
            raw = json.loads((args.tile_root / url.split("/")[-1]).read_text(encoding="utf-8-sig"))
        validate(stage, raw)
        ground, high, roads = EXTRA_SITES[stage]
        print(stage, NAMES[stage], f"{MAPS[stage][0]}×{len(TERRAIN[stage])}", roads)
        if args.grid:
            print("\n".join(TERRAIN[stage]))
        for is_high, sites in enumerate((ground, high)):
            line = []
            for x, y, d in sites:
                item = f"({x},{y}){arrows[d]}"
                if (stage, x, y, d) in BLOCK_ONLY:
                    item += " [原地阻挡，正前方为高台]"
                if args.pixels:
                    item += f" 普通{center(stage, x, y, high=is_high)} 侧视{center(stage, x, y, True, is_high)}"
                line.append(item)
            print("高台" if is_high else "地面", "  ".join(line))
        a, b = TRADEOFFS[stage]
        print(f"静态取舍示例　P1 入口或分叉 {a}　P2 近蓝防线 {b}")
        print(NOTES[stage])
        print(url, "\n")


if __name__ == "__main__":
    main()
