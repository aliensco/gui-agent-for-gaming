from PIL import Image

from .grid_mapping import grid_center


class DemoVision:
    """仅识别 C 的测试色块。费用、生命和击杀是固定样例值，不是 OCR。"""

    grid_center = staticmethod(grid_center)

    def analyze(self, folder, frame):
        with Image.open(folder / frame["image"]) as img:
            if img.size != (480, 400) or list(img.size) != frame["size"]:
                raise ValueError("测试图尺寸不匹配")
            occupied = [
                [x, y]
                for x in range(6)
                for y in range(4)
                if img.getpixel(tuple(grid_center("demo-v1", [x, y]))) == (255, 165, 0)
            ]
            cards = []
            for i, (name, cost) in enumerate([("芬", 9), ("克洛丝", 12)]):
                center = [55 + 100 * i, 365]
                if img.getpixel(tuple(center)) == (0, 255, 255):
                    cards.append(dict(name=name, center=center, cost=cost, available=True))
            win = img.getpixel((400, 360)) == (0, 255, 0)
        return dict(
            cards=cards,
            occupied=occupied,
            calib_id="demo-v1",
            cost=24 - (21 - sum(c["cost"] for c in cards)),
            phase="win" if win else "battle",
            life=3,
            kills=len(occupied),
        )
