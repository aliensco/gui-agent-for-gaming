"""C 的离线替身。只画合成测试图，正式采集器需另行实现 Camera。"""

from PIL import Image, ImageDraw


class DemoCamera:
    def __init__(self):
        self.marks = []
        self.deployed = set()

    def capture(self, folder, frame_id):
        img = Image.new("RGB", (480, 400), "#263546")
        draw = ImageDraw.Draw(img)
        for x in range(6):
            for y in range(4):
                draw.rectangle((80 * x, 80 * y, 80 * x + 79, 80 * y + 79), outline="white")
        for cx, cy in self.marks:
            draw.ellipse((cx - 14, cy - 14, cx + 14, cy + 14), fill="orange")
        for i, name in enumerate(("芬", "克洛丝")):
            if name in self.deployed:
                continue
            left = 20 + i * 100
            draw.rectangle((left, 340, left + 70, 390), fill="cyan")
        done = len(self.marks) == 2
        if done:
            draw.rectangle((360, 340, 460, 390), fill="lime")
        name = f"frame-{frame_id:04}.png"
        img.save(folder / name)
        return {"image": name, "size": list(img.size), "view": "settlement" if done else "battle"}
