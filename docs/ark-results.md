# 雷电 9.1 实测与战场读数对照

共三关五次开发演习。P01 是 1-7 受监督联调。P02 至 P05 为另两关的[首测与复测](ark-transfer.md)，四场共核验 204 张图片，22 次局内策略请求，9 次主程序自动回执。P04 的程序外选向单独登记。P03 和 P05 无动作接管。五次均不计正式组间评测。

本目录说明截至 2026 年 12 月 26 日的项目证据。解压完整 ZIP，在 Windows PowerShell 切换到解压后的根目录。已有环境可以直接双击 verify-evidence.cmd。首次使用其他机器时安装依赖。

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py -m ark.evidence
& $py -m unittest discover -s tests -p "test_ark*.py" -q
```

复算不会启动模拟器，不需密钥。首次下载依赖需要网络。verified 表示记录内部一致。摘要、图像与日志由项目本地生成，不能证明服务端签名或账号归属。请独立核对图片与读数。原始材料只用于课程分析，权利归原权利人。

## 验证内容

| 材料 | 已核验 | 适用范围 |
|---|---|---|
| runs/ark9-check | 真实官服 2.8.01、Android 9、720P、云端协议页识别 | 2 张同图，1 次图文调用，0 个游戏动作 |
| runs/ark9-check/steady | 10 个图层采样窗口，单实例和全局参数都为 30 | 启动后非战斗图层 51.61–59.06 FPS，不能宣称锁帧 |
| runs/ark-hud | 4 张公开战斗图，12 次真实 DeepSeek 请求 | 同输入读数与工具调用对照，不计进实机局次 |
| runs/ark-grid | [单个地面局部投影](ark-public-grid.md)，9 点拟合、6 点留出检验 | 同地图同机位，非本机战斗标定 |
| runs/ark-plan | 28 个预登记试验位 | 尚未进行正式分组对局，胜率未定义 |
| runs/ark-17-pilot | [查看原始录像、四次手势与结果](../runs/ark-17-pilot/index.html) | 1-7 暴君，受监督演习一局，三星 |
| runs/ark-17-reading | 同局四帧，三种设置均为 20/20 | 12 次独立请求，复用首轮，估算上界 0.024200 元 |
| runs/ark-pairs | 两帧中共 7 个提案，11 次请求 | 单独调模型，未派发，估算上界 0.034896 元 |

旧雷电 5 的记录保存在 runs/ark-check，执行 python -m ark.verify 可离线复核。新实例请显式指定 python -m ark.verify runs/ark9-check。设备自检期间雷电的按键教学提示遮挡了实际画面，保护检查拒绝继续，未获取完整开局录像。雷电自带透明按键层只有在类名、进程、顶层归属、DPI 和尺寸位置同时吻合时才通过几何检查，仍须比对 ADB 画面。

## 1-7 的实机证据

用户选关，登录并准备编队。Codex 根据新画面提出两个部署候选，逐次发起请求并控制时机。deepseek-flash 选择方案，本地端派发两次点击和八段滑动。第一次轮询在加载时结束，之后只重读屏幕，未再次开局。四次决策都读取了新截图和已派发列表，合计估价上界 0.008450 元。山和能天使卡牌实际为 10、13 费，模型两次理由写成 8 费。分别有 18、20 点可用，实战未因此卡住。

| 目标 | 当前费用 / 可部署 | 请求 → 观测 | 选向画面 | 部署回执 |
|---|---|---|---|---|
| 山 | 18 / 8 | (2,3) → (2,3) | 上 | 031 |
| 能天使 | 20 / 7 | (1,2) → (1,2) | 右 | 036 |
| 煌 | 31 / 6 | (2,4) → (3,4) | 右 | 041 |
| 艾雅法拉 | 32 / 5 | (1,4) → (1,4) | 右 | 047 |

- [录像索引](ark-film.md)对应原片 4675 张解码帧中的 24 张，方向判定来自录像中的选向箭头。[落点](ark-landing.md)独立从动作前后新生命条估计。048 和 049 仍能看到四条。两类图各自判断落点，结果相同。
- 实战录像有 180 秒限制。第二名干员选向前有约 65 秒等待。录像结束后停止派发。另存两张末段画面与两张结算裁剪，时间可从各目录 records.jsonl 核对。最后可读击杀 33/41，耐久 10。结算只确认关卡、行动结束与三枚勋章，未填补最终计数。原始结算含账号信息，不附原图。颜色检查仅佐证这两张裁剪。
- [本地 OCR 复核](ark-real-digits.md)来自同局五张模板帧及另外十三张图。用于对照的读数、配对提案和[菱形保护](ark-pilot.md)均在局后完成。当局脚本见 runs/ark-17-pilot/recorded-source.txt。
- 关卡几何参考 [MAA 地形与相机参数](https://raw.githubusercontent.com/MaaAssistantArknights/MaaResource/main/resource/Arknights-Tile-Pos/main_01-07-obt-main-level_main_01-07.json)和 [TileCalc2](https://raw.githubusercontent.com/MaaAssistantArknights/MaaAssistantArknights/dev/3rdparty/include/Arknights-Tile-Pos/TileCalc2.hpp)。只使用静态投影和地形，不读取敌人波次、内部状态或现成攻略。
- 运行 python -m ark.trial 单独核对该局。python -m ark.evidence 还复查公开图实验和设备记录。若要从 MP4 重新解码 24 个时刻，运行 python -m ark.film --out runs/film-recheck。各项均无需游戏、联网或密钥。

## 设置与图层帧率

[雷电针对明日方舟的支持说明](https://help.ldmnq.com/docs/ming-ri-fang-zhou-shan-tui-wen-ti-jjff)和[游戏内帧率设置说明](https://help.ldmnq.com/docs/ming-ri-fang-zhou-yun-xing-ka-dun-you-hua-fang-fa/n)可用于定位设置。只在模拟器关闭且已备份时配置。雷电 9.1.99 本机默认实例为 0。开机后核验 wm size 和实际 PNG 尺寸。高级设置是 2 核、3072 MB、1280×720、240 dpi。多开设置 framesPerSecond 与单实例 basicSettings.fps 记录为 30，单开界面只提供 60 或更高档。本次 1-7 战斗期间另采了 10 个重叠窗口，27.17–28.18 FPS，均值约 27.60。不能推断整局恒定帧率。

```powershell
& $py -m ark.ld9 --review runs/ark9-ready/battle
& $py -m ark.ld9 --out runs/measure-new --count 10
```

第二条只访问本地默认实例的图层时间和模拟器参数，不读取图像、账号或密钥。记录 Android SurfaceFlinger 官服 Unity SurfaceView 的显示时间，去掉零、未完成值和重复时间。每个历史窗口以间隔数除以首末时间差，相邻窗口会重叠。此值不同于 Windows 最终显示、模拟器限帧值、模型推理频率和录像编码帧率。perf 另存一段有加载中断的启动采样，其中一个窗口最大空档 7.5 秒，没有把它解释为战斗卡顿。

## 识别实验

图片来源为九游 [SV-7](https://www.9game.cn/mrfz/5128889.html)、[5-7](https://www.9game.cn/news/3328165.html)、[6-7](https://www.9game.cn/news/4022033.html)。inputs/labels.json 记录原始链接、人工目视标签与未缩放 PNG 摘要。五个字段为击杀、总数、剩余耐久、部署费用和可部署人数。评分时 null 按错误计，人眼标签独立于模型输入。三种条件均为 deepseek-flash，禁止发出游戏操作。

- direct 沿用 review 第一轮的全图输出，直接结束，不重复计费。
- review 允许模型自行选 upper、lower、both、none 四种操作。OpenCV 按归一化矩形放大所选区域后最多再问一次。首轮选 none 或 null 时直接停止。
- skill 使用同样的模型、工具和调用限制，只加 [HUD 读数规则](../skills/ark/HUD/SKILL.md)。每个案例目录包括 protocol.json、请求参数、工具中间图、最终输出及用量。未选择工具时不生成裁剪图。

正式汇总见 summary.json。预试时模型用 null 表示不再复核，旧协议中断。修订后所有条件从头正式运行。pilot-sv-early 只保留预试证据，不并入正式统计，详情见 status.json。受限字段合并是失败后提出的事后离线重放，不排除同一批样本上的过拟合。

```powershell
& $py -m ark.hud --review runs/ark-hud
& $py -m ark.public_grid
```

仅在希望重跑付费实验、已确认截图可发送时使用以下命令。最多 4 次请求。新输出目录不能覆盖原始记录。模型有随机性，重新推理不保证结果相同。

```powershell
$key = Join-Path ([Environment]::GetFolderPath("Desktop")) "api.txt"
& $py -m ark.hud --image runs/ark-hud/inputs/chapter-5.png --key-file $key --reviewed --out runs/another-review
```

## 继续现场验证

请查阅[本机指南](ark.md)、[标定步骤](ark-calibrate.md)及[离线复核](ark-replay.md)。普通账号只做无输入采集，避开账号、验证码等页面。自动控制需符合获准测试范围，准备已选择演习、已关闭代理指挥的固定编队，并取得本机三个视角和两层格位的独立标定。人工或公开截图复核没有资格填入自动通关统计。
