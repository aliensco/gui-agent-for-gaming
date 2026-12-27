# 1-7「暴君」演习录像核对

同一场有人监督的演习中，四人都上场，四次选向箭头都符合指令，三人落在计划格。**煌向右，落在目标右侧一格。** 这四次操作共享同一局战况，不能当成四局，也不能据此推断其他关卡的准确率。

## 关键帧

坐标写作（列，行），左上角为（0，0）。时间为录屏内秒数，帧号从 0 开始。每行可以从左向右回看。

| 干员 | 目标 → 画面落格 | 拖动中 | 选向界面 | 高亮箭头 | 部署后 |
|---|---|---|---|---|---|
| 山 | (2,3) → (2,3) | [37.999](../runs/ark-film/01-drag.png) | [38.450](../runs/ark-film/01-selector.png) | [48.567 ↑](../runs/ark-film/01-arrow.png) | [48.968](../runs/ark-film/01-after.png) |
| 能天使 | (1,2) → (1,2) | [58.369](../runs/ark-film/02-drag.png) | [58.718](../runs/ark-film/02-selector.png) | [125.404 →](../runs/ark-film/02-arrow.png) | [125.990](../runs/ark-film/02-after.png) |
| 煌 | (2,4) → **(3,4)** | [136.374](../runs/ark-film/03-drag.png) | [136.876](../runs/ark-film/03-selector.png) | [144.200 →](../runs/ark-film/03-arrow.png) | [144.816](../runs/ark-film/03-after.png) |
| 艾雅法拉 | (1,4) → (1,4) | [167.109](../runs/ark-film/04-drag.png) | [167.680](../runs/ark-film/04-selector.png) | [174.617 →](../runs/ark-film/04-arrow.png) | [175.320](../runs/ark-film/04-after.png) |

[查看四步对照图](../runs/ark-film/overview.jpg) · [查看逐帧索引与文件摘要](../runs/ark-film/index.json)

### 煌的偏格证据

1. 计划目标 (2,4)，主机下发拖动终点 (439,442)，对应侧视镜头。操作返回只说明命令结束。
2. [悬停帧](../runs/ark-film/03-hover.png)中，煌在震撼装置下方。切回普通镜头后，候选 (2,4) 与 (3,4) 的中心分别约为 (296,427) 和 (411,427)。
3. 第 3693 帧中新增青色血条的外接框为 (370,457,82,7)，依次表示左上角 x、y、宽、高。横向中心为 411，与 (3,4) 对齐。[第四次部署后](../runs/ark-film/04-after.png)仍能在同一格看到煌。高度、镜头和格位依据 [1-7 公开地形与相机数据](https://raw.githubusercontent.com/MaaAssistantArknights/MaaResource/main/resource/Arknights-Tile-Pos/main_01-07-obt-main-level_main_01-07.json) 和 [投影模型](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/dev/3rdparty/include/Arknights-Tile-Pos/TileCalc2.hpp) 核对。
4. 这次拖动期间，视频时间戳从 136.056 秒跳到 136.307 秒。其间 251 毫秒没有采样画面。录像能确认偏格结果，无法区分输入采样、镜头切换或其他原因。

## 复现和证据边界

在仓库根目录使用已安装 OpenCV、NumPy 的 Python 环境运行。

```powershell
python -m ark.film
python -m unittest tests.test_ark_film -v
```

输入为 `runs/ark-17-pilot/trial.mp4` 与同目录的 `events.jsonl`。输出在 `runs/ark-film/`，含 24 张未绘制标注的 1280×720 解码原帧、一张缩略对照图及 JSON 索引。原始录像、日志和生成图片仅保存在本地，仓库的源码副本可能不含这些素材。复核工具没有设备连接、触控与联网逻辑。

* **时间对齐**　用日志事件时间减去录屏启动事件的 25,323 毫秒，得到近似的录像内时间。按每次派发与回执形成的窗口人工逐帧选点。视频共有 4,675 帧，末帧在 179.986 秒，最长相邻帧间隔 2.961 秒。程序按顺序解码并匹配呈现时间戳（PTS），记录至少 150 毫秒的空档，不插帧，不用平均帧率推算帧号。
* **人工选择**　每次保留部署前、拖动中、松手前、选向界面、箭头高亮、部署后六帧。手工选定的时间点绑定这份录像与日志的 SHA-256。替换任一输入会停止，避免把本次标注套到另一局。能天使两张选向图间隔较长，日志中两次手势也间隔约 67 秒。
* **视觉核对**　比较绿色覆盖面积，检查选向菱形与取消按钮所在区域的白色、红色像素。箭头方向由高亮连通域相对于拖放终点的位置判断。落格取普通镜头部署前后新增的唯一青色血条，在左侧汇合区的候选格中定位。方向或落格证据不唯一时记为空。阈值针对本次地图、分辨率和选定画面，尚无独立测试集验证。
* **结果解释**　`requested_tile` 与 `requested_direction` 来自决策记录，`place` 和 `face` 是主机手势及返回时间。`visual` 保存图像测量，`tile_match` 和 `direction_match` 分别比较结果。这里仅核对部署，结算需另看结算画面。
