# DeepSeek 直接看图操作蓝叠

从已进入战斗的画面开始，手动完成登录、编队和开局，关闭游戏内代理指挥。只在允许自动化和传输战斗画面的环境中使用。不要用账号页、聊天、支付或商店画面测试。第一轮请全程看护。模型可能误判按钮和坐标。

## 环境

推荐 Python 3.12，使用桌面交互会话。克隆后在仓库根目录执行。

Windows 10/11 + BlueStacks 5（HD-Player.exe，PowerShell）

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements-gui.txt
& $py -m agents.play --list
& $py -m agents.play --delay 5
```

macOS + BlueStacks Air（Apple Silicon）

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-gui.txt
.venv/bin/python -m agents.play --list
.venv/bin/python -m agents.play --delay 5
```

macOS 沿用 C 的 Quartz 后端，需屏幕录制权限，执行动作另需辅助功能权限。Windows 使用前台客户区物理像素，保持窗口完全可见。不要让终端或通知覆盖战斗区。

## 分步联调

1. `--list` 只列可见横屏窗口号与区域。多个窗口时加 `--window 窗口号`，不得选择其他程序。空字典表示未找到支持的窗口。
2. 不加其他开关时只存本地截图。看到倒计时后切回蓝叠。检查 runs/gui/时间戳/000001.jpg，确保只有游戏内容。用 `--crop 左 上 右 下` 排除边栏与标题栏，四项都是裁掉的宽度。Windows 相对客户区默认 0 0 0 0（物理像素），macOS 相对完整窗口默认 0 32 32 0（逻辑点）。模型入口要求约 16:9 的横屏区域。
3. 设置 [DeepSeek 密钥](decision.md)。先只开 `--deepseek --steps 1`。这会将战斗预览、最近动作与指令发往官方 API。检查 view-*.png 和 events.jsonl 的 model_proposal、local_plan。仅在目标点正确后打开输入。以下以仅有一个窗口和默认裁剪为例，其他情况附加上一步的参数。
4. `--execute` 允许有限步操作。按住 Esc 或切走停止输入；正在等待的模型请求可能继续计费直到返回。画面变化过大、焦点丢失、越界、旧帧或重复手势会停止。每次启动需要再次显式指定执行。若停在方向界面，先人工检查并复位。

Windows

```powershell
& $py -m agents.play --deepseek --steps 1
& $py -m agents.play --deepseek --execute --steps 4
& $py main.py --budget
```

macOS

```sh
.venv/bin/python -m agents.play --deepseek --steps 1
.venv/bin/python -m agents.play --deepseek --execute --steps 4
.venv/bin/python main.py --budget
```

默认最多 8 次请求，单次运行最多 30 次，等待和最后复查都消耗步数。默认观察有效期 15 秒，可通过 --ttl-ms 调整。100 元预算是每台机器当前用户的本地累计限制，不能跨机器同步。使用同一密钥时建议只在一台设备上启用付费调用。401 时检查密钥，不会回退到模拟推理。

## 数据流和复核

A 的 GuiStep 只允许 click、drag、wait、stop。模型返回当前帧号和 960 像素宽预览图内的点。C 的 GUI.request 把坐标映射到原图，Game 再检查本次观察是否已消费、当前窗口和图像差异。实际部署可能需要连续两次请求，先拖动卡片，下一帧确认方向面板后再拖动定向。鼠标已发送仅记 unknown，由下一次观察复核。limit_unverified 表示步数用完但最后手势尚未确认。模型判断结算不等于人工验证通关。

每局目录保留 JPEG 原图、模型看到的 PNG、按采集顺序组成的 run.mp4 和 events.jsonl。视频编码 10 FPS，决策间隔不均匀，用 t_ms 统计延迟。model_usage 记录 token 与估计费用。原始截图和记录仅在本地，分享前先脱敏。

## 两个入口的区别

本工具直接走 C 的 GUI 接口，适合测试看图定位和拖放。main.py 的双角色路径仍用合成环境。Coordinator 现在兼容 C 的 JPEG 与 unknown 标签，但必须有 B 确认的 battle 状态和匹配的标定。使用 LiveController 仍需 B 的 inspect、confirm 和真实格位映射。不要把本工具的结果计入 G0–G3。

离线回归命令为 `python -m unittest tests.test_gui tests.test_c_bluestacks tests.test_c_live -v`。测试使用合成图、模拟 HTTP 和替代鼠标；平台专用测试按操作系统选择。不会发送付费请求或移动真实鼠标。
