"""固定 HUD 的白字数字 OCR。ROI 只含一个数，不含图标或进度分隔符。"""

from functools import lru_cache
from string import digits

import cv2
import numpy as np


def _glyphs(crop: np.ndarray) -> list[np.ndarray]:
    """提取同一行连通域。截断、粘连、残片都可能改变数值，整行拒读。"""
    if not isinstance(crop, np.ndarray) or crop.dtype != np.uint8:
        raise ValueError("数字图像应为 uint8 灰度或 BGR")
    if crop.ndim != 2 and not (crop.ndim == 3 and crop.shape[2] == 3):
        raise ValueError("数字图像应为灰度或 BGR")
    height, width = crop.shape[:2]
    if height < 9 or width < 3:
        return []
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    if int(gray.max()) - int(gray.min()) < 50:
        return []
    otsu, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    binary = (gray > max(130, otsu)).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(binary)
    boxes = sorted(
        (int(x), int(y), int(w), int(h), i)
        for i, (x, y, w, h, area) in enumerate(stats[1:], 1)
        if area > 3
    )
    if not boxes:
        return []
    tallest = max(b[3] for b in boxes)
    previous_end = 0
    result = []
    for x, y, w, h, label in boxes:
        if (
            x <= 0
            or y <= 0
            or x + w >= width
            or y + h >= height
            or x < previous_end
            or abs(y - boxes[0][1]) > tallest * 0.18
            or h < max(7, height * 0.30, tallest * 0.78)
            or not 0.10 <= w / h <= 1.08
        ):
            return []
        mask = labels[y : y + h, x : x + w] == label
        if not 0.10 <= mask.mean() <= 0.94:
            return []
        result.append(mask)
        previous_end = x + w
    return result


def _feature(mask: np.ndarray) -> np.ndarray:
    # 零均值、单位长度，内积即归一化互相关；不让外部留白影响匹配。
    patch = cv2.resize(mask.astype(np.float32), (24, 32), interpolation=cv2.INTER_AREA)
    vector = cv2.GaussianBlur(patch, (3, 3), 0.75).ravel()
    vector -= vector.mean()
    return vector / max(float(np.linalg.norm(vector)), 1e-8)


def _templates(samples: dict[str, list[np.ndarray]]) -> list[np.ndarray]:
    if set(samples) != set(digits) or any(not samples[d] for d in digits):
        raise ValueError("请为 0 至 9 每类提供至少一个独立的标定样本")
    templates = []
    for digit in digits:
        vectors = []
        for image in samples[digit]:
            masks = _glyphs(image)
            if len(masks) != 1:
                raise ValueError(f"{digit} 的模板必须是带边距的单个完整白字")
            vectors.append(_feature(masks[0]))
        templates.append(np.stack(vectors))
    return templates


@lru_cache(maxsize=1)
def _demo_templates() -> list[np.ndarray]:
    """仅供合成回归。实机从独立标定帧按字体采样，不使用留出集。"""
    samples = {d: [] for d in digits}
    for digit in digits:
        for font in (cv2.FONT_HERSHEY_DUPLEX, cv2.FONT_HERSHEY_SIMPLEX):
            for size, stroke in ((0.8, 1), (0.8, 2), (1.0, 2), (1.2, 2), (1.5, 3)):
                img = np.zeros((48, 48), np.uint8)
                cv2.putText(img, digit, (5, 40), font, size, 255, stroke, cv2.LINE_AA)
                samples[digit].append(img)
    return _templates(samples)


class DigitReader:
    """每类可给多张同字体、不同抗锯齿的单字图，按类取最高相似度。"""

    def __init__(
        self,
        samples: dict[str, list[np.ndarray]] | None = None,
        threshold: float = 0.72,
        margin: float = 0.035,
    ):
        if not 0 <= threshold <= 1 or not 0 <= margin <= 1:
            raise ValueError("匹配阈值及类间分差应在 0 到 1 范围内")
        self.threshold = threshold
        self.margin = margin
        self._bank = _demo_templates() if samples is None else _templates(samples)

    def read(self, crop: np.ndarray, maximum: int = 99) -> tuple[int | None, float]:
        """返回整数及最弱位匹配分（非概率）。任一位不可靠时数值为 None。"""
        if type(maximum) is not int or maximum < 0:
            raise ValueError("数值上界应为非负整数")
        masks = _glyphs(crop)
        if not masks or len(masks) > len(str(maximum)):
            return None, 0.0
        value, confidence = 0, 1.0
        for mask in masks:
            query = _feature(mask)
            scores = [float((templates @ query).max()) for templates in self._bank]
            best, runner_up = sorted(range(10), key=scores.__getitem__, reverse=True)[:2]
            score = scores[best]
            confidence = max(0.0, min(confidence, score))
            if score < self.threshold or score - scores[runner_up] <= self.margin:
                return None, confidence
            value = value * 10 + best
        return (value if value <= maximum else None), confidence
