# C 岗 · 蓝叠独立操作与协作接口

> 跨平台 DeepSeek 入口见 [看图操作说明](gui-play.md)。下文的 Quartz、MaaFramework 和 benchmark 命令仅用于 Mac。

在 Mac 上启动 BlueStacks Air，手动完成登录、选关和编队。使用横屏，关闭游戏内代理指挥和键位映射浮层。只在允许自动化的环境中使用。登录、购买、补充理智和账号页面不做操作或录制。

## 先试截图选点

在仓库根目录运行。独立工具不需要主程序、模型密钥、MAA 任务文件或 B 的识别模块。需要带 Tk 的 Python 3.12，系统为 Apple Silicon macOS。

```sh
uv venv --python 3.12
uv pip install -r environment/bluestacks/requirements.txt
.venv/bin/python -m environment.bluestacks.capture
.venv/bin/python -m environment.bluestacks click
.venv/bin/python -m environment.bluestacks drag
```

第一条 Python 命令显示截屏和辅助功能权限、蓝叠窗口号及边界。选点命令默认只做预览。运行后 5 秒内切回蓝叠，等待本地选点窗出现。点击选一个点，拖动依次选起终点。保存后查看 runs/manual-*/preview.png 和 plan.json。关闭选点窗或按 Esc 取消。

需要实际操作时，以下三条每次只选一条。先在可逆界面确认坐标。加上 --execute 后仍须在预览中确认并在 5 秒内切回蓝叠。

```sh
.venv/bin/python -m environment.bluestacks click --execute
.venv/bin/python -m environment.bluestacks drag --duration 350 --execute
.venv/bin/python -m environment.bluestacks start --execute
```

start 由人标记“开始行动”位置，只点击一次。不会自动寻找按钮、选择关卡或循环开局。手动工具对比全图和目标局部差异，不识别具体弹窗内容，需人工检查选点。画面变化过大时重新取帧。操作时按住 Esc、切走窗口或遮挡内容区会触发停止。中断拖动时仍会释放左键。已发送动作保留前后截图，未经判定记 unknown。

## 标定与录制

下方 52537 是一次测试时的窗口号，要换成 capture 列出的当前值。默认裁剪 0 32 32 0 依次为左、上、右、下的 macOS 逻辑点。标题栏、侧栏或全屏状态变化后要重新校准。跨屏移动后需重新绑定。

```sh
.venv/bin/python -m environment.bluestacks.calibrate 52537 runs/cal01
.venv/bin/python -m environment.bluestacks.recorder 52537 runs/clip01 --crop 0 32 32 0 --seconds 15
.venv/bin/python -m environment.bluestacks.benchmark 52537 runs/compare01 --crop 0 32 32 0 --window-only
```

标定输出两张原图、ruler.png 刻度与 window.json。用新的目录保存每次运行。标定、手动工具和录制可传 --backend maa 使用独立的 MaaFramework 截图进程。默认 quartz。只读诊断 --window-only 可在其他窗口遮挡时抓取指定蓝叠窗口，禁止输入。常规录制和鼠标操作始终要求前台无遮挡。

录制保留逐帧 JPEG、无声 run.mp4 和 events.jsonl。帧号从 1 起，视频第 n 帧对应采集 frame_id=n。奇数边长在视频右或下补一像素，定位以原图为准。视频按 10 FPS 编码，额外取帧或处理变慢会改变回放速度，真实耗时以事件 t_ms 为准。长时间录制注意磁盘占用，分享给 B 之前人工脱敏。

## 独立 Python 接口

在蓝叠位于前台时调用。只用当前截图里的坐标，每条动作之前重新 observe。下段默认预览，测试点仅用于检查换算。真实程序应替换成当前画面的定位结果。不要把模型返回的任意像素直接喂给鼠标。

```python
from environment.bluestacks.client import open_game

with open_game("runs/probe01", armed=False) as game:
    frame = game.observe()
    width, height = frame["size"]
    print(game.click(frame["frame_id"], [width // 2, height // 2]))
```

同样支持 drag(frame_id, start, end, duration_ms=350) 和 start_once(frame_id, point)。仅显式 armed=True 时启用输入。单个 Game 实例最多发送一次 start_once。每次观察只接受一条操作。模型耗时超过 max_age_ms（默认 1500 毫秒）则丢弃建议。超时值需根据战况和实际延迟调整。

## 和 A、B、E 对接

装好根目录 requirements.txt 后可使用 environment.bluestacks.session.session。该适配层独立于手动工具，保留 ports.py 的调用顺序。主仓 main.py 仍是纯演示，play_demo 硬编码 mode=demo，正式评测不能直接复用这个结果标签。

```python
from environment.bluestacks.session import session

# log 是 E 的 RunLog，vision 和两个回调由本地视觉侧提供。
with session(log, window_id=wid, crop=(0,32,32,0), calib_id=calib_id,
             inspect=inspect, confirm=confirm, max_age_ms=1500, armed=False) as (camera, driver):
    frame = log.emit("frame", frame_id=0, **camera.capture(log.folder, 0))
    state = log.emit("state", frame_id=0, **vision.analyze(log.folder, frame))
    # A 将 planner.decide 的结果经 log.emit 包装成符合 contracts.py 的 action。
    # driver.execute(action, state, vision) 后必须重新 capture、analyze，再调用 verify。
```

- A 把角色输出合并为单个语义动作。部署只交干员、格位、方向。技能和撤退按 tile 传入。stop 由 A 处理。开始行动独立于协作协议。模型不持有控制器。耗时从触发推理的原始帧开始计算，不能用新时间戳延长旧指令。
- B 的 inspect(path, action, expected_phase) 必须实际识别新截图，只有确认指定关卡、无弹窗且状态可操作才返回 safe=True。所有视角返回实际 phase、calib_id。battle 还需 cards、cost、occupied。部署前 vision.grid_center 返回拖动视角落点，技能或撤退前返回普通视角格心，B 需按当前动作选择视角。direction 返回实际 tile、origin 和 ends（方向到端点的字典）。selected 返回实际 tile、skill_enabled 或 retreat_enabled 以及 skill 或 retreat 按钮像素。
- B 的 confirm(action, after) 通过 after 的帧号复查目标、朝向或技能效果。单凭格位占用不足以判成功。缺少识别能力时返回 False，禁止用恒真函数替代。
- E 的主日志与 capture/events.jsonl 分开。binding.offset_ms 加子日志 t_ms 得到主日志相对毫秒，frame_binding 关联主帧和录像帧，check 关联动作与复查画面。只允许 ok、rejected、unknown 进入回执。部分执行或效果不明时停止，不自动重发。

## 复用选择与证据

| 参考实现 | 采用的部分 | 仍需项目实现 |
|---|---|---|
| [MAA BattleHelper](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/723f303f55a781c29f78682345e08a1f5fa49fe1/src/MaaCore/Task/BattleHelper.cpp#L409) 与 [手势配置](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/723f303f55a781c29f78682345e08a1f5fa49fe1/resource/tasks/tasks.json#L4805) | 参考先拖卡再定向、按距离调时。首段最少 300 ms，间隔 200 ms，定向 150 ms 为初值 | 自行测蓝叠落点与延迟，保留中间复查。排除关卡文件、现成作业与内部占用表 |
| [MaaFramework MacOSController](https://github.com/MaaXYZ/MaaFramework/blob/4b93acfc7fe277dc61da834fafe17986bd6e7e21/source/binding/Python/maa/controller.py#L990) | 直接调用 maafw 6.0.0 的连接、原尺寸截图和取图接口，禁用框架输入 | 自行裁剪、处理 Retina、保护焦点、分段停止和写入录像。独立进程隔离 OpenCV 库 |
| [Agent Bridge](https://github.com/mc-dl/arknights-agent-bridge/blob/30b5300/arkbridge/actions.py#L323) | 参考动作绑定观察、端点检查、预览和日志 | 自行实现桌面坐标、过期控制和回执 |
| [arknights-auto-try](https://github.com/github19155/arknights-auto-try/blob/a02b51e/src/engine/battle_review.py) | 参考录像与动作时间关联 | 不接入 Copilot 攻略 |
| [arknights_ai](https://github.com/LCY-0113/arknights_ai/blob/e7e9b91/arknights_ai/env/adb_controller.py) 与 [arknights-llm-agent](https://github.com/axdvgnjzxcvbnml/arknights-llm-agent/blob/1d74cec/action/action_executor.py#L67) | 参考语义动作拆分、默认预览。后者源码注明真机部署待校准 | 不沿用 ADB 固定点或模拟执行结果 |
| [MaaIntelligentAssistant](https://github.com/hzy-hits/MaaIntelligentAssistant) 与 [arknights-mcp](https://github.com/Yum0Rin/arknights-mcp) | 参考模型调用受限工具的边界 | 组内直接使用 Python，暂不引入远程控制服务或账号数据 |

本地蓝叠 5.21.795.7549 官服资源下载画面，只读顺序测试，每个后端 30 帧。去掉首帧后统计抓取、JPEG 和视频写入总耗时，不含节流等待。两组都解码出 30 帧。Quartz 为 2392×1346，中位 56.44 ms，P95 72.50 ms。MaaFramework 为 1196×673，中位 197.10 ms，P95 344.41 ms。之前出现过 MaaFramework 首帧超时，两者输出分辨率也不同。该结果仅用于选择本机默认后端。未验证战斗识别、鼠标命中率或通关。

```sh
uv pip install -r requirements.txt
.venv/bin/python -m unittest discover -v
.venv/bin/python main.py --group G2
```

## 给看图模型逐步调用

在仓库根目录执行 `.venv/bin/python -m environment.bluestacks.agent --delay 5`，切回蓝叠。默认预览，加入 `--execute` 才发送输入，`--record` 开启连续录制。标准输入输出每行一个 JSON 对象。模型读取返回的 image 文件，以 size 对应的预览坐标决定下一步。每次操作必须使用最新 frame。以下为独立的格式示例，坐标和帧号应按实际画面替换。

```jsonl
{"op":"observe"}
{"op":"crop","frame":1,"box":[20,20,150,100]}
{"op":"click","frame":1,"point":[120,45]}
{"op":"drag","frame":3,"point":[300,460],"end":[450,260],"ms":400}
{"op":"wait","ms":800}
{"op":"stop"}
```

crop 只放大原帧，不改变主画面的坐标系。动作后的 unknown 表示尚待看图复核。若界面仍在过渡，先 wait 或 observe，不自动重发。响应过期后重新观察。执行模式检测到失焦或遮挡时会停止本次会话，恢复蓝叠前台后需重新启动工具。登录、购买、资源补充和结算时停止输入。

执行动作后，`after` 记录刚操作完的帧号，下一步看返回的 `image`，使用对应的 `frame`。两次截图之间每隔约 100 ms 采样一次，最多 9 次。工具根据缩略图变化给出 `visual_feedback`，只描述画面变化，不能确认操作成功。

- `settled` 表示画面明显变化后连续两次采样变化很小，仍需看图确认目标。
- `moving` 表示采样结束时画面尚未稳定，可先等待再观察。
- `unchanged` 表示未检测到明显变化，小按钮或局部数字变化可能被忽略，先放大检查。
- `null` 表示没有完成采样，例如预览、拒绝执行或会话中断。
