"""截图按 BGR 读取。路径限制在当前局或标定目录，支持 Windows 中文名。"""

from pathlib import Path

import cv2
import numpy as np


def read_image(folder, name):
    root = Path(folder).resolve()
    path = (root / name).resolve()
    if Path(name).is_absolute() or not path.is_relative_to(root):
        raise ValueError("图像应为目录内相对路径")
    data = path.read_bytes()
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
    if img is None:
        raise ValueError(f"无法解码图像 {name}")
    return img


def save_image(path, img):
    path = Path(path)
    ok, encoded = cv2.imencode(".png", img)
    if not ok:
        raise OSError(f"无法编码 PNG 图像 {path.name}")
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(encoded.tobytes())


def crop(img, rect):
    x, y, w, h = rect
    if (
        not all(type(v) is int for v in rect)
        or min(x, y) < 0
        or min(w, h) < 1
        or x + w > img.shape[1]
        or y + h > img.shape[0]
    ):
        raise ValueError(f"区域越界或无效 {rect}")
    return img[y : y + h, x : x + w]


def similarity(first, second):
    """同位置同尺寸的模板相似度。保留亮度差，避免把灰色冷却卡当亮卡。"""
    return max(0.0, 1.0 - cv2.norm(first, second, cv2.NORM_L2) / (255 * first.size**0.5))
