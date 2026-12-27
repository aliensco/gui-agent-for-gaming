"""固定内容区、阵容和地图的离线视觉实现。仅依赖当前图像和独立标定帧。"""

import hashlib
import json
from pathlib import Path

import cv2

from .geometry import VIEWS, Geometry
from .images import crop, read_image, similarity
from .ocr import DigitReader


def _unknown():
    return dict(
        cards=[], occupied=[], calib_id=None, cost=None, phase="unknown", life=None, kills=None
    )


class BattleVision:
    """每个采集流单独实例化。analyze 遵循 ports.Vision；inspect 额外返回诊断信息。"""

    def __init__(self, profile_path):
        path = Path(profile_path)
        cfg = self.config = json.loads(path.read_text(encoding="utf-8-sig"))
        self.source = cfg["source"]
        if self.source not in ("synthetic", "capture"):
            raise ValueError("标定数据来源不明")
        self.geo = Geometry(cfg)
        self.size = self.geo.size
        self._current = None
        self.reference_hashes = set()
        self.reference_pixels = set()
        cache = {}

        def load(name):
            if name not in cache:
                img = read_image(path.parent, name)
                if img.shape[1::-1] != self.size:
                    raise ValueError(f"标定帧尺寸不符 {name}")
                self.reference_hashes.add(
                    hashlib.sha256((path.parent / name).read_bytes()).hexdigest()
                )
                self.reference_pixels.add(hashlib.sha256(img.tobytes()).hexdigest())
                cache[name] = img
            return cache[name]

        def patch(spec):
            return crop(load(spec["image"]), spec["rect"]).copy()

        # 参考帧清单覆盖用于手工取点的原图，便于验收时排查重复样本。
        for name in cfg["references"]:
            load(name)
        self.anchors = {}
        for kind in (*VIEWS, "win", "loss"):
            spec = cfg["anchors"][kind]
            self.anchors[kind] = (spec["rect"], patch(spec))
        self.landmarks = {}
        for view, specs in cfg.get("landmarks", {}).items():
            self.landmarks[view] = [(s["rect"], patch(s)) for s in specs]
        if self.source == "capture" and any(not self.landmarks.get(v) for v in VIEWS):
            raise ValueError("实机每个视角至少标一处固定地形，用于检查镜头位移")
        digits = cfg.get("digits")
        if not digits and self.source == "capture":
            raise ValueError("实机配置需提供独立标定的 0–9 数字模板")
        self.reader = DigitReader(
            {k: [patch(s) for s in items] for k, items in digits.items()} if digits else None,
            **cfg.get("ocr", {}),
        )
        self.icons = {name: patch(op["icon"]) for name, op in cfg["operators"].items()}
        if not self.icons or any(float(t.std(axis=(0, 1)).max()) < 10 for t in self.icons.values()):
            raise ValueError("固定阵容需要具有纹理的头像模板")
        self.ready = patch(cfg["ready"])
        self.tiles = [t for layer in cfg["tiles"].values() for t in layer]
        self.empty = {}
        for tile in self.tiles:
            rect = self._tile_box(tile)
            self.empty[tuple(tile)] = crop(load(cfg["empty"]), rect).copy()
        self.positive = []
        for spec in cfg.get("occupied", []):
            direction = spec.get("direction")
            if direction not in (None, "up", "down", "left", "right"):
                raise ValueError("错误的朝向样本")
            tile = spec["tile"]
            self.positive.append(
                (tile, direction, crop(load(spec["image"]), self._tile_box(tile)).copy())
            )
        for op in cfg["operators"].values():
            if op["layer"] not in ("ground", "high"):
                raise ValueError("干员部署层错误")
        for rect in cfg["roi"].values():
            crop(load(cfg["empty"]), rect)
        self.thresholds = dict(
            anchor=0.92, landmark=0.92, avatar=0.84, ready=0.92, empty=0.94, occupied=0.90
        )
        self.thresholds.update(cfg.get("thresholds", {}))
        if not all(0 < v <= 1 for v in self.thresholds.values()):
            raise ValueError("匹配阈值必须在 (0, 1] 内")

    def _tile_box(self, tile):
        x, y = self.geo.grid_center(self.geo.calibration_id("battle"), tile)
        w = self.geo.cell_width("battle", tile)
        # 以格宽为单位，可按素材调整到脚下标识或有区分度的立绘区域。
        dx, dy, rw, rh = self.config.get("tile_patch", [-0.23, -0.23, 0.46, 0.46])
        return [x + round(dx * w), y + round(dy * w), round(rw * w), round(rh * w)]

    def _phase(self, img, declared, detail):
        scores = {kind: similarity(crop(img, r), t) for kind, (r, t) in self.anchors.items()}
        detail["scores"]["anchors"] = scores
        a, b = sorted(scores, key=scores.get, reverse=True)[:2]
        if scores[a] < self.thresholds["anchor"] or scores[a] - scores[b] < 0.035:
            detail["reasons"].append("unrecognized_scene")
            return "unknown"
        view = "settlement" if a in ("win", "loss") else a
        if declared not in (view, "unknown"):
            detail["reasons"].append("view_mismatch")
            return "unknown"
        for rect, ref in self.landmarks.get(view, []):
            score = similarity(crop(img, rect), ref)
            detail["scores"].setdefault("landmarks", []).append(score)
            if score < self.thresholds["landmark"]:
                detail["reasons"].append("camera_moved")
                return "unknown"
        detail["view"] = view
        return a if view == "settlement" else "battle"

    def _cards(self, img, cost, detail):
        """每个头像在整个栏内重新搜索。重复匹配、身份冲突均不得返回假坐标。"""
        bx, by, bw, bh = self.config["roi"]["bar"]
        bar = crop(img, [bx, by, bw, bh])
        found = []
        for name, icon in self.icons.items():
            h, w = icon.shape[:2]
            if w > bw or h > bh:
                raise ValueError("卡片头像大于干员栏")
            response = cv2.matchTemplate(bar, icon, cv2.TM_CCOEFF_NORMED)
            _, peak, _, (x, y) = cv2.minMaxLoc(response)
            detail["scores"]["avatars"][name] = peak
            if peak < self.thresholds["avatar"]:
                continue
            response[max(0, y - h // 2) : y + h // 2 + 1, max(0, x - w // 2) : x + w // 2 + 1] = -1
            if response.max() >= self.thresholds["avatar"] and peak - response.max() < 0.04:
                detail["reasons"].append("duplicate_avatar:" + name)
                continue
            found.append((name, bx + x, by + y, w, h))

        cards = []
        for name, x, y, w, h in found:
            if any(
                other != name and abs(x - ox) < w * 0.6 and abs(y - oy) < h * 0.6
                for other, ox, oy, _, _ in found
            ):
                detail["reasons"].append("ambiguous_avatar:" + name)
                continue
            op = self.config["operators"][name]
            dx, dy = op["center"]
            point = [x + dx, y + dy]
            if not (bx <= point[0] < bx + bw and by <= point[1] < by + bh):
                detail["reasons"].append("invalid_center:" + name)
                continue
            rx, ry = op["ready_offset"]
            cx, cy, cw, ch = op["cost_rect"]
            try:
                status = crop(img, [x + rx, y + ry, self.ready.shape[1], self.ready.shape[0]])
                price, score = self.reader.read(crop(img, [x + cx, y + cy, cw, ch]))
            except ValueError:
                detail["reasons"].append("truncated_card:" + name)
                continue
            ready = similarity(status, self.ready)
            detail["scores"]["cards"][name] = dict(ready=ready, cost=score)
            if price is None:
                detail["reasons"].append("unread_card_cost:" + name)
            ok = ready >= self.thresholds["ready"] and None not in (cost, price) and cost >= price
            cards.append(dict(name=name, center=point, cost=price, available=ok))
        return sorted(cards, key=lambda c: c["center"][0])

    def _board(self, img, state, detail):
        free = []
        for tile in self.tiles:
            region = crop(img, self._tile_box(tile))
            empty = similarity(region, self.empty[tuple(tile)])
            matches = [
                (similarity(region, pic), facing) for at, facing, pic in self.positive if at == tile
            ]
            occupied, direction = max(matches, default=(0, None), key=lambda m: m[0])
            status = "unknown"
            if empty >= self.thresholds["empty"] and empty - occupied >= 0.035:
                free.append(tile)
                status = "empty"
            elif occupied >= self.thresholds["occupied"] and occupied - empty >= 0.035:
                state["occupied"].append(tile)
                status = "occupied"
                if any(d != direction and occupied - s < 0.035 for s, d in matches):
                    direction = None
            else:
                detail["reasons"].append(f"uncertain_tile:{tile}")
            detail["tiles"].append(
                dict(
                    tile=tile,
                    status=status,
                    empty_score=empty,
                    occupied_score=occupied,
                    direction=direction if status == "occupied" else None,
                )
            )
        detail["legal"] = {
            name: [t for t in free if self.geo.layer(t) == op["layer"]]
            for name, op in self.config["operators"].items()
        }

    def inspect(self, folder, frame):
        self._current = None
        state = _unknown()
        detail = dict(
            source=self.source,
            avatar_threshold=self.thresholds["avatar"],
            run_id=frame.get("run_id"),
            frame_id=frame.get("frame_id"),
            view="unknown",
            scores=dict(cost=0.0, avatars={}, cards={}),
            tiles=[],
            legal={},
            reasons=[],
        )
        img = read_image(folder, frame["image"])
        if img.shape[1::-1] != self.size or list(self.size) != frame["size"]:
            detail["reasons"].append("size_mismatch")
            return state, detail
        state["phase"] = self._phase(img, frame["view"], detail)
        if state["phase"] != "battle":
            return state, detail
        view = detail["view"]
        state["calib_id"] = self.geo.calibration_id(view)
        if view == "battle":
            for key, limit in (("cost", 99), ("life", 99), ("kills", 9999)):
                val, conf = self.reader.read(crop(img, self.config["roi"][key]), limit)
                state[key] = val
                detail["scores"][key] = conf
                if val is None:
                    detail["reasons"].append("unread_" + key)
            state["cards"] = self._cards(img, state["cost"], detail)
            self._board(img, state, detail)
            # v1 没有“格位未知”字段，不能把不确定的格子解释为可部署。
            if any(t["status"] == "unknown" for t in detail["tiles"]):
                state.update(phase="unknown", calib_id=None)
                detail["legal"] = {}
                for card in state["cards"]:
                    card["available"] = False
        self._current = state["calib_id"]
        return state, detail

    def observe(self, folder, frame):
        """单次识别，同时提供 v1 业务字段、诊断和适配 A.Coordinator 的当前棋盘。"""
        state, detail = self.inspect(folder, frame)
        board = None
        if (
            frame["view"] == detail["view"] == "battle"
            and state["phase"] == "battle"
            and state["cost"] is not None
        ):
            board = dict(
                calib_id=state["calib_id"],
                legal=detail["legal"],
                description=self.config.get(
                    "description", "左上为原点。按当帧空格与费用筛选可部署候选。"
                ),
            )
        return state, detail, board

    def analyze(self, folder, frame):
        return self.inspect(folder, frame)[0]

    def grid_center(self, calib_id, tile):
        if not self._current or self._current != calib_id:
            raise ValueError("请使用最近一帧已核验的视角和版本")
        return self.geo.grid_center(calib_id, tile)
