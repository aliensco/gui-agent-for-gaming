"""五人联调的 Python 调用面。事件字段由 contracts.py 定义。"""

from pathlib import Path
from typing import Protocol


class Camera(Protocol):
    def capture(self, folder: Path, frame_id: int) -> dict:
        """C 保存图片，返回 image、size、view。"""
        ...


class Vision(Protocol):
    def analyze(self, folder: Path, frame: dict) -> dict:
        """B 返回状态内容，frame_id 由主循环绑定。"""
        ...

    def grid_center(self, calib_id: str, tile: list[int]) -> list[int]:
        """B 将格位转换为内容区像素，越界抛 ValueError。"""
        ...


class Planner(Protocol):
    def decide(self, frame: dict, state: dict, policy: dict, skills: list[str]) -> dict:
        """A 返回 type 和动作参数。单次规划组只允许首帧生成计划。"""
        ...


class Controller(Protocol):
    def execute(self, action: dict, state: dict, vision: Vision) -> str:
        """C 返回 sent、wait 或拒绝原因。发送不代表成功。"""
        ...

    def verify(self, action: dict, after: dict, sent: str) -> tuple[str, str]:
        """C 使用 B 的新状态返回 status、reason。"""
        ...
