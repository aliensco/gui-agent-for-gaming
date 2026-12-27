# 两轮部署坐标的离线复核

在含 `runs/formal28` 和 `runs/round2c` 的完整课程包根目录执行。输出须为新目录。复核不连接模拟器或云端，不覆盖实测文件。

```powershell
python -m ark.round2_coordinates --root . --out runs/ark-coordinates
python -m unittest tests.test_ark_round2_coordinates -v
```

`report.md` 是两轮汇总，`coordinates.csv` 每次放置授权一行，`summary.json` 保留完整字段与未封存局号。每轮从成功复现四角、画面完整且适合局部放大的截图中，选择最接近本轮偏差中位数的一帧用于插图。橙色十字为实际拖动终点，蓝点表示角点，青点表示角点均值。截图只保留战场局部，坐标仍按 1280×720 原图标记。

## 对照一行日志

1. 按 `round`、`slot` 定位局目录。核对票据、结果与事件摘要，按 `authorized` 找到部署前复查原图和动作。DeepSeek 侧提议干员、逻辑格和朝向。客户端按本地静态地图、普通或侧视相机、地面或高台进行投影，得到 `normal_px` 与 `projected_px`。ADB 放置手势后两个坐标构成 `requested_px`。它由本地程序下发，游戏服务器没有提供像素真值。
2. `selector` 指放置后的首次选向截图。工具检查原图 SHA-256，按 [首次定位](../ark/pilot.py)、[第二轮补充定位](../ark/round2_face.py) 和 [边缘推断](../ark/edge_face.py) 的顺序重新检测，`recheck` 标记是否重现原日志四角。每次取原记录四个角点的平均位置，按欧氏距离复算其与拖动终点的偏差。表中的 `dx_px` 和 `dy_px` 均为测量值减终点。带画外角点的边缘框单列计数。
3. `retry_frame` 为同一次放置的选向补发。所有反馈列入 `feedback_frames`，只有满足日志成功条件的才有 `receipt`。缺回执、未放下、偏格和中断都保留。详细手势与计费证据另用 `python -m ark.study verify-media runs/formal28 base-B` 等命令复核。

## 准确率的边界

可测率采用有完整原几何记录的选向帧数除以全部首次选向帧数。程序同时报告可测子集中偏差不超过 32 px 的比例，以及以全部首次选向帧为分母的达标比例。缺测不计为达标，首次选向图都缺失时另计 `no_selector`。中位数和 P95 只在可测子集上计算，采用线性插值。无可测样本时保留空值。

32 px 是运行时经验门槛。触控指令与投影一致只能说明执行端使用了预期坐标。选向框复测仍依赖相同算法，不能据此报告人工标注准确率、最终朝向准确率或通关率。单测用合成框检查边界、缺测、补发和篡改，不计入真实统计。
