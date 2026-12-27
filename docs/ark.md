# 明日方舟 · Windows 现场联调指南

目标是在指定雷电安卓模拟器中，依据当前截图和中文规则产生部署提案，使用新画面确认结果。默认**只读**。已另行完成一场授权范围内的 [1-7 受监督演习](ark-results.md)。程序把无输入的设备检查、持久化采集、付费图文请求和主动控制分成独立命令。前三者都不会向关卡派发操作。

## 当前已验证的范围

- **启动阶段环境**为雷电 9.1.99.0、Android 9、官服 2.8.01、1280 × 720、240 dpi、2 核、3072 MB。核对了真实窗口和设备。两次启动截图的 SHA-256 相同，直接送一张给 deepseek-flash 后识别为 agreement。当前实例的数据在 `runs/ark9-check`。配置目标 30 FPS，实测启动阶段图层仍有高于 30 的记录，不能承诺战斗锁帧。[最新证据与复现](ark-results.md)另列了四张公开战斗截图的读数实验。

### 更换模拟器之前的历史记录

- 在雷电 5.0.44 所在的 LDPlayer4 目录通过本地 ADB 检出 Android 7.1.2，分辨率 1920 × 1080。旧 ADB 的 shell 输出需恢复一层 CRLF，测试覆盖了该分支。
- 鹰角官服版本 2.8.01，包名 `com.hypergryph.arknights`。确认前台后采集两帧，初次启动的协议弹窗保持静止，二者摘要相同。两次采图耗时分别为 705 和 631 毫秒，均含采集后的前台核对。
- DeepSeek 官方模型列表鉴权成功。一次独立的实机图文调用读取了第一张协议弹窗，输出 agreement、dialog、can_deploy=false。原图摘要与模型端调用日志记录的输入摘要一致。没有派发鼠标或触控事件。原始用量和耗时在 `runs/ark-check/recognition.json`。
- 1-7 有本机局部标定和三星结算。专用工具以 ADB 派发，下面的通用 Windows 运行器仍需独立的完整配置。六组实验计划仅登记，场景编号供排期使用，需以账号已解锁的关卡和固定编队为准。换模拟器后必须重查设备、窗口、渲染尺寸与注册包，旧实例中的应用不会自动计入新实例。

解压后执行 `python -m ark.verify` 可以在离线状态复核两帧、调用图的摘要与模型分类、用量和操作数。现场采集时的 device.json 使用旧字段 key_configured，仅表示默认密钥位置状态。外部文件鉴权结果单独见 cloud.json。

## 本机资源建议

现场为 Surface Pro 8，i5-1135G7、8 GB 内存、Iris Xe 核显。旧实例为 4 核、3072 MB、1920 × 1080。旧版在看到协议页后进程曾退出，原因未确定。新实例只使用一台模拟器和云端推理，避免本地大模型占用内存。

根据[雷电针对明日方舟的支持说明](https://help.ldmnq.com/docs/ming-ri-fang-zhou-shan-tui-wen-ti-jjff)改用 9.1。换机时先在旧模拟器退出后做了本地实例备份，再卸载 5.0.44 并安装 9.1.99。旧数据未导入新机。旧版和新版模拟器的设备镜像、安装程序、游戏包、密钥及账号均不随项目分发。

## 1　准备与自检

使用 64 位 Python 3.12 或 3.13。解压项目后在项目根目录运行。双击 `verify-ark.cmd` 可执行本项目的离线测试和设备检查。不会安装模拟器、接受协议、登录或调用付费模型。模拟器必须先由使用者打开。

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py -m unittest discover -s tests -p "test_ark*.py" -v
& $py -m ark doctor --frames
```

若有新旧版本并存，先仅打开需要的实例。可在 PowerShell 设置 `$env:ARK_ADB` 为目标安装目录中 adb.exe 的完整路径，再在诊断命令使用 `--serial emulator-5554` 等本机实际设备号。多设备不自动猜选。windows 列表是实时可见的渲染子窗口，最小化后可能为空，恢复窗口后重查。使用外部密钥文件时 key_in_default_locations 可以为 false，最终鉴权看下一项的 ok 字段。

## 2　鉴权及只读采图

密钥优先使用独立本地文件，文件中只应有一条 DeepSeek 密钥。不要把它放进项目、报告、终端命令正文或版本库。若使用环境变量 DEEPSEEK_API_KEY，请省略密钥文件参数。首次打开游戏时由账号持有人阅读并决定是否接受协议。采集前关闭通知，避开登录、账号、验证码、实名信息和充值页面。工具不会越过这些页面。

```powershell
$key = Join-Path ([Environment]::GetFolderPath("Desktop")) "api.txt"
& $py -m ark deepseek --key-file $key
& $py -m ark.observe capture --count 2 --out data/one
& $py -m ark.observe capture --count 60 --interval 0.2 --out data/raw-1-7
```

第一条 Cloud 命令只请求模型列表。采图命令无鼠标权限，只核验 Android 前台活动，活动变化或键盘弹出即停止，不使用 Windows 桌面截图。实际采样间隔包括每次 ADB 的传输时间。输出目录下创建 `STOP` 可结束长时间采集。目录已存在时拒绝覆盖。

仅在本人检查选中的一帧、确认图片中没有个人信息且允许 API 计费后，才使用下列可选命令。它只提交该 PNG 和固定分类指令。返回值是场景类别、证据类型以及可否部署，绝不转换为动作。原图及模型回包按摘要复核。每次调用使用一个新输出名。

```powershell
& $py -m ark.observe classify data/one/capture-00001.png --reviewed --key-file $key --out data/one/screen.json
```

用量按实际回包记录。仓库现有计费器按 Flash 高峰输入、输出单价计算保守上界，不能直接当作账单。正式测试前核对[官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)与[图片输入说明](https://api-docs.deepseek.com/zh-cn/guides/vision/)。账本保存于本机，不随项目发送。

## 3　用实机图建立标定

操作者自行选好一个普通关卡、固定编队及倍速。使用上一步的只读采集留存独立标定图。需要最终演习确认页、空战场、拖动、选朝向、目标落地、卡片、数字、胜利和失败的标定画面。分开保留评估用帧。具体标注顺序见[标定向导](ark-calibrate.md)。

```powershell
& $py -m ark.calibrate data/raw-1-7 --out data/1-7
& $py -m ark validate --config data/1-7/session.json
```

session.json 支持可选字段 masks，用原屏像素矩形 [x,y,w,h] 的数组遮挡模型输入。手工确认隐私区域和视角，遮挡不会自动识别敏感信息。标定和原始证据仍只存本地。标定图生成的 profile.json 与模板共同决定格心和身份。如正常战斗 UI、阵容、缩放或字体变化，需要重新标定。程序拒绝 source 为 synthetic 的配置。未标方向的落点不会被授权。

## 4　计划与正式实验

[A–F 实验说明](ark-study.md)附带两代预算、候选、冻结和核验命令。程序只创建计划，不会自动循环开局。示例用 1-7 训练、1-8 迁移、2-1 留出，包内 `runs/ark-plan` 已有一份空计划。重新登记请用新路径。

```powershell
& $py -m ark.study init runs/my-study --train 1-7 --transfer 1-8 --holdout 2-1
& $py -m ark.study list runs/my-study
```

**仅在可合法自动化且已明确获准的测试环境中使用下一段。** 参考[鹰角官方封禁处理公示](https://ak.hypergryph.com/news/2022123218.html)。演习模式本身不构成测试许可。1-7 试验没有使用本段通用执行器。只允许本人事先选择演习、完成编队、关闭代理指挥并核对演习标志。不得让程序操作商店、账号、理智补充或付费道具。

```powershell
& $py -m ark run --config data/1-7/session.json --study runs/my-study --slot base-D --key-file $key --one-practice
& $py -m ark.study verify-media runs/my-study base-D
& $py -m ark.study report runs/my-study
```

运行会查验当前活动、指定模拟器窗口、关卡、演习标志和开战按钮。只允许一次开始。窗口切换、尺寸变化、输入过期、异常界面等会限制或中止输入。F12 或局目录下的 STOP 触发停手。两段拖动前和松手前都重新核对画面，任何方向或落地证据不足均不重发。若进行人工接管须先触发停止并在核验中标明。默认最多 20 次模型请求，双角色每次决策用两次。对局最大时长默认 480 秒。模型超时以中断登记，避免重复计费。

费用变化默认使提案失效。仅在使用独立录像测出自然回费速度后，允许通过 max_recovery 指定相同的受控上限。程序还按经过时间限制涨幅，卡片、耐久、击杀、占位、标定任一不符仍拒绝。暂未实测该窗口。自动战术当前覆盖部署、选方向、等待和停止。未验证自动开技能、撤退或暂停恢复。结算时无法识别的数值留空，last_visible 只是最后一次战斗读数。

只有开始点击成功才记启动，双段手势发送完成才记一次动作。胜负要求先出现可读战斗状态，再连续核对两张结算图。没有确认部署的胜利图作为中断留证。若已有确认部署且决策调用达到上限，只继续观察结算。课程方案的连续决策验收还需核查 `verify-media` 的 `new_image_replanned`，并人工核对两次部署及无人接管的整局视频。单项判定不能替代整体核验。

## 5　研究与开源参考

- [TowerMind 论文](https://arxiv.org/abs/2601.05899)与[代码](https://github.com/tb6147877/TowerMind)启发图像、语言、结构化观察之间的区分。项目中的结构化读数只能来自截图。记录不可支付、旧提案和指向不可证实方向的拒绝，不从模拟器脚本提取未来波次。
- [MAA 源码](https://github.com/MaaAssistantArknights/MaaAssistantArknights)与[战斗流程协议](https://docs.maa.plus/zh-cn/protocol/copilot-schema.html)用于核对部署、干员名、格位和方向的语义。此项目由模型产生候选，没有导入关卡作业。
- [ArknightsAutoHelper](https://github.com/ArknightsAutoHelper/ArknightsAutoHelper)提供 ADB 与屏幕识别的开源参考。本机截屏兼容性由实测确认，正式操控还需要独立的雷电窗口验证。
- 原始代码来自 [aliensco/gui-agent-for-gaming](https://github.com/aliensco/gui-agent-for-gaming/)。项目工作分支为 feat/arknights-live。此版本按更新的七页实战方案区分 A–F 实验组与 A–E 人员岗位。
