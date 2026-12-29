"""从本地已标注的演习帧生成小型零均值相关滤波器，不保存原始画面。"""

import argparse
import hashlib
from pathlib import Path

import cv2
import numpy as np

AIR = "coach/games/pilot-review/3-1/2/"
CLOAKED = "coach/games/pilot-review/3-1/1/091-view.png"
PARA = "challenge/games/posts-full/2-6/2/113-view.png"


def load(path, sha):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError(f"标注帧不匹配 {path.name}")
    gray = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE)
    if gray is None or gray.shape != (720, 1280):
        raise ValueError("标注帧尺寸错误")
    return gray


def scale(patch, ratio):
    return cv2.resize(patch, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA)


def filters(folder):
    late = load(
        folder / AIR / "188-view.png",
        "30d093a484767732eb2fa3672b4eb4b48d313e97f395a7d18d21056942ced698",
    )
    early = load(
        folder / AIR / "181-view.png",
        "10a2d6421bb9b1b08540e511ed1dcf0a6e9274cd0b3ed7d4dc1fa794c6c6cc3a",
    )
    hidden = load(
        folder / CLOAKED, "72531bf21ac28612c99a89c1d5f1a1bb0ab071842f92fdc967273b1ac4f7fe9e"
    )
    soldier = load(
        folder / PARA, "240fde265710e158c0aef579eb1bf8e8bd305df26b3af3101fcec92f753ada6d"
    )[419:477, 1027:1097]
    patches = [late[316:366, 1047:1116], late[317:362, 437:492], early[316:360, 476:539]]
    for p in patches:
        for ratio in (0.43, 0.5):
            yield "air", 0, 0, scale(p, ratio)
    # 两次缩放与演习时顺序一致。偏移以原图为单位，指向脚底落格。
    for p in (soldier, cv2.flip(soldier, 1)):
        for ratio in (0.72, 0.82, 0.92, 1.0, 1.08):
            yield "para", round(32 * ratio), round(88 * ratio), scale(scale(p, ratio), 0.5)
    for x in (548, 614, 894):
        yield "hidden", 24, 91, scale(hidden[253:344, x : x + 48], 0.5)


def build(folder, dest):
    bank = {}
    for i, (kind, x, y, patch) in enumerate(filters(folder)):
        kernel = patch.astype(np.float32)
        kernel -= kernel.mean()
        bank[f"{kind}_{i}_{x}_{y}"] = kernel / np.linalg.norm(kernel)
    np.savez_compressed(dest, **bank)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("dest", type=Path)
    args = cli.parse_args()
    build(args.folder, args.dest)
