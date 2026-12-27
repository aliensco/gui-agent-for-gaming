"""B 岗的内容区几何。地图角点 [u,v] 与格心 [列+.5,行+.5] 分开处理。"""

import hashlib
import json
import math

import cv2
import numpy as np

VIEWS = ("battle", "drag", "direction")
LAYERS = ("ground", "high")


def _pair(value, *, integer=False):
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError("需要二维坐标")
    types = (int,) if integer else (int, float)
    if not all(type(n) in types and abs(n) < 2**31 for n in value):
        raise ValueError("坐标类型或取值非法")
    return tuple(value)


def _project(matrix, uv):
    x, y, depth = matrix @ (*uv, 1.0)
    if abs(depth) < 1e-8:
        raise ValueError("标定投影退化")
    return [float(x / depth), float(y / depth)]


def _fit(points, grid, size):
    """每层独立最小二乘拟合。标错的控制点要求复查，不静默丢弃。"""
    if not isinstance(points, list) or len(points) < 4:
        raise ValueError("每个视角的每一层至少需要四个标定交点")
    src, dst = [], []
    for row in points:
        if not isinstance(row, (list, tuple)) or len(row) != 4:
            raise ValueError("标定行应为 [u,v,px,py]")
        u, v = _pair(row[:2])
        px, py = _pair(row[2:])
        if not (0 <= u <= grid[0] and 0 <= v <= grid[1]):
            raise ValueError("标定点超出地图")
        if not (0 <= px <= size[0] and 0 <= py <= size[1]):
            raise ValueError("标定点超出截图")
        src.append((u, v))
        dst.append((px, py))
    if len(set(src)) != len(src) or len(set(dst)) != len(dst):
        raise ValueError("标定点重复")
    # 例如五点中四点共线时，OpenCV 仍可能返回拟合残差极小的任意解。
    # 单应矩阵只有八个自由度，两组齐次方程至少要给出八条独立约束。
    p = np.column_stack((src, np.ones(len(src))))
    z = np.zeros_like(p)
    x, y = np.float64(dst).T
    constraints = np.block([[p, z, -x[:, None] * p], [z, p, -y[:, None] * p]])
    if np.linalg.matrix_rank(constraints) < 8:
        raise ValueError("标定点分布退化，请增加不同位置的交点")
    try:
        matrix, _ = cv2.findHomography(np.float64(src), np.float64(dst), method=0)
    except cv2.error as exc:
        raise ValueError("无法计算单应矩阵") from exc
    if matrix is None or not np.isfinite(matrix).all() or np.linalg.matrix_rank(matrix) < 3:
        raise ValueError("标定点共线或无法确定单应矩阵")
    # 归一化后的齐次分母是仿射函数。四角均为正，整张地图才不会跨越消失线。
    cols, rows = grid
    corners = ((0, 0), (cols, 0), (cols, rows), (0, rows))
    if any(matrix[2] @ (*pt, 1.0) < 1e-6 for pt in corners):
        raise ValueError("标定在地图内出现投影奇点")
    tl, tr, br, bl = [_project(matrix, pt) for pt in corners]
    if np.linalg.det(matrix) <= 0 or not (
        tl[0] < tr[0] and bl[0] < br[0] and tl[1] < bl[1] and tr[1] < br[1]
    ):
        raise ValueError("请核对坐标顺序，列向右、行向下")
    errors = []
    for (u, v), target in zip(src, dst, strict=True):
        pred = _project(matrix, (u, v))
        err = math.dist(pred, target)
        # 以当前行的一格为单位，避免远近透视或分辨率变化导致阈值失效。
        step = 1 if u + 1 <= cols else -1
        width = math.dist(pred, _project(matrix, (u + step, v)))
        if width < 1 or err >= width / 4:
            raise ValueError("标定重投影误差过大或格宽不足一像素")
        errors.append(err)
    return matrix, max(errors)


class Geometry:
    """保存 3 个视角 × 2 个高度的标定。摄像机视角变化后须使用新视角 ID。"""

    def __init__(self, config):
        try:
            self.size = _pair(config["size"], integer=True)
            self.grid = _pair(config["grid"], integer=True)
            revision = config["revision"]
            if (
                min(*self.size, *self.grid) <= 0
                or not isinstance(revision, str)
                or not revision.strip()
            ):
                raise ValueError("需要正的截图尺寸、地图尺寸和非空标定版本")
            self._tiles = {}
            for layer in LAYERS:
                for tile in config["tiles"][layer]:
                    key = self._tile(tile)
                    if key in self._tiles:
                        raise ValueError(f"部署格重复或高度冲突 {key}")
                    self._tiles[key] = layer
            self._matrices = {}
            self.fit_errors = {}
            self.control_points = {}
            views = {}
            for view in VIEWS:
                views[view], self.fit_errors[view] = {}, {}
                for layer in LAYERS:
                    points = config["views"][view][layer]
                    try:
                        matrix, error = _fit(points, self.grid, self.size)
                    except ValueError as exc:
                        raise ValueError(f"{view}/{layer} 标定失败，{exc}") from exc
                    self._matrices[view, layer] = matrix
                    self.fit_errors[view][layer] = error
                    self.control_points[view, layer] = frozenset((u, v) for u, v, _, _ in points)
                    views[view][layer] = points
        except (KeyError, TypeError) as exc:
            raise ValueError(f"标定配置缺失或类型错误 {exc}") from exc

        # 只指纹化实际参与标定的字段。留出标签、识别结果不参与拟合或版本生成。
        inputs = [revision, self.size, self.grid, sorted(self._tiles.items()), views]
        token = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
        self._ids = {view: f"{revision}-{view}-{token}" for view in VIEWS}

    def _tile(self, tile):
        x, y = _pair(tile, integer=True)
        if not (0 <= x < self.grid[0] and 0 <= y < self.grid[1]):
            raise ValueError("格子越界")
        return x, y

    def calibration_id(self, view):
        if view not in VIEWS:
            raise ValueError("未标定的视角")
        return self._ids[view]

    def layer(self, tile):
        """未标注的区域仅在绘制攻击范围时按地面处理，不能作为部署目标。"""
        return self._tiles.get(self._tile(tile), "ground")

    def project(self, view, layer, uv):
        if view not in VIEWS or layer not in LAYERS:
            raise ValueError("未知视角或地图高度")
        u, v = _pair(uv)
        if not (0 <= u <= self.grid[0] and 0 <= v <= self.grid[1]):
            raise ValueError("投影点越界")
        return _project(self._matrices[view, layer], (u, v))

    def grid_center(self, calib_id, tile):
        """C 请求部署位置。返回截图内容区整数像素，不加桌面偏移。"""
        if not isinstance(calib_id, str) or calib_id not in self._ids.values():
            raise ValueError("标定已失效或视角未知")
        view = next(k for k, value in self._ids.items() if value == calib_id)
        x, y = self._tile(tile)
        if (x, y) not in self._tiles:
            raise ValueError("不在已标注的可部署格内")
        uv = (x + 0.5, y + 0.5)
        px, py = map(round, self.project(view, self.layer(tile), uv))
        if not (0 <= px < self.size[0] and 0 <= py < self.size[1]):
            raise ValueError("预测格心不在截图内容区")
        return [px, py]

    def polygon(self, view, tile):
        """按左上、右上、右下、左下依次给出四角，供绘图和取样。"""
        x, y = self._tile(tile)
        layer = self.layer(tile)
        corners = ((x, y), (x + 1, y), (x + 1, y + 1), (x, y + 1))
        return [list(map(round, self.project(view, layer, uv))) for uv in corners]

    def cell_width(self, view, tile):
        """该格左右边中点的投影距离。使用浮点坐标，避免先取整造成误差。"""
        x, y = self._tile(tile)
        layer = self.layer(tile)
        left = self.project(view, layer, (x, y + 0.5))
        right = self.project(view, layer, (x + 1, y + 0.5))
        width = math.dist(left, right)
        if width < 1:
            raise ValueError("格宽不足一像素")
        return width

    def measure(self, view, tile, observed):
        """留出格心用实际交给 C 的整数落点核验。等于四分之一格也计失败。"""
        predicted = self.grid_center(self.calibration_id(view), tile)
        error = math.dist(predicted, _pair(observed))
        width = self.cell_width(view, tile)
        ratio = error / width
        return dict(
            predicted=predicted,
            error_px=error,
            width_px=width,
            error_cells=ratio,
            passed=ratio < 0.25 and not math.isclose(ratio, 0.25, rel_tol=1e-12),
        )

    def coverage(self, tile, offsets, direction):
        """朝右模板在图像坐标系中旋转后平移。保留道路等非部署格。"""
        x, y = self._tile(tile)
        directions = ("right", "down", "left", "up")
        if direction not in directions or not isinstance(offsets, (list, tuple)):
            raise ValueError("无效的朝向或攻击范围模板")
        result = []
        for offset in offsets:
            dx, dy = _pair(offset, integer=True)
            for _ in range(directions.index(direction)):
                dx, dy = -dy, dx
            col, row = x + dx, y + dy
            if 0 <= col < self.grid[0] and 0 <= row < self.grid[1]:
                if [col, row] not in result:
                    result.append([col, row])
        return result
