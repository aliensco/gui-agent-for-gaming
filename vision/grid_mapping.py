"""B 的标定替身。实际需按视角、分辨率、地面/高台分别标定。"""


def grid_center(calib_id, tile):
    x, y = tile
    if calib_id != "demo-v1" or not (0 <= x < 6 and 0 <= y < 4):
        raise ValueError("未知标定或格子越界")
    return [80 * x + 40, 80 * y + 40]
