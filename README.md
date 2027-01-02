# 明日方舟 · 多模态 GUI Agent

[技术报告](course/report.pdf) · [实机运行附录](course/trace.pdf) · [80 局逐局数据](runs/comparison/episodes.csv) · [视觉评测](runs/vision56/report.md) · [代码和资料来源](docs/两轮实验-代码与资料来源.md) · [演示与下载](https://github.com/aliensco/gui-agent-for-gaming/releases/tag/arknights-cv-80-v1)

在官服演习中，先用截图识别费用、卡栏、耐久与地形。空间角色筛选可部署位置，费用角色确定出人顺序与预留，执行器复拍当前局面并校验输入。下一步取决于费用变化、卡片消失、血条与部署余位等回执。地图、干员库和可选方向来自已标定的范围。

## D 岗补充实验

![2-6 同一帧对照。原版无法确认风笛的选向框，新版延长两条白边推算出屏幕外的右角，中心偏差为 17.897 像素。](docs/d-vision/figures/right.png)

| 实验报告 | 演习截图对比 | 结果 |
|---|---|---|
| [边缘选向](docs/d-vision/placement.md) | [2-6 右角](docs/d-vision/figures/right.png) · [3-6 底角](docs/d-vision/figures/bottom.png) · [3-3 实测](docs/d-vision/figures/near-right.png) | 同一批 513 张截图，确认数从 459 增至 511，容差仍为 32 像素 |
| [卡栏与选向框相连](docs/d-vision/placement-bar.md) | [3-6 选向](docs/d-vision/figures/bar-held.png) · [黍落地](docs/d-vision/figures/bar-landed.png) | 898 张选向原图中，确认数从 856 增至 860。两次实机复测均确认黍落地 |
| [部署坐标校准](docs/d-vision/camera.md) | [2-5 澄闪的蓝条](docs/d-vision/figures/camera.png) | 两次复测都在首帧确认落地，原版都要等到第二帧 |
| [MuMu 读帧](docs/d-vision/capture.md) | [2-4 凛御银灰部署对照](docs/d-vision/figures/capture.png) | 五关交替测试，读帧中位耗时从 279.92 降至 48.00 毫秒。另测五局，814 帧中有 784 帧低于 100 毫秒 |
| [观察频率](docs/d-vision/sampling.md) | [2-4 下路的一秒](docs/d-vision/figures/sampling.png) | 三关的观察间隔中位数降至 207–211 毫秒。另测 63 张原图，PNG 编码耗时中位数下降约 25% |

原有 2-6、3-6 的选向图和蓝条图在同一帧上对比两版识别结果，3-3 展示两局的选向与部署回执。读帧和观察频率图取自不同局，按[帧号与原图摘要](docs/d-vision/figures/frames.csv)核对。投影与读帧对照沿用已有战术选择，短轮询组和对照组三关均为三星。以上结果与原报告的 80 局分开统计，默认设置不变。

[高难演习、整池禁半与三星复用](docs/d-retries/README.md)记录了另一组独立实验。H7-4 同队复问组连续两次三星，H5-4 禁半队从失败画面复盘出下路漏点后也取得三星。报告并列全部失败局与对照组，附实拍画面、部署顺序和离线复算方法。

在已校验地图和编队的独立演习中，可以按需选择以下模块。示例放在已有的 `round2.profile()` 作用域内，各选项可单独移除。MuMu 的共享读帧需要对应的设备适配器，接入方法见[读帧说明](docs/d-vision/capture.md)。

```python
from ark import round2
from evolution.d_camera import calibrate
from evolution.d_placement import extended_selectors
from evolution.d_sampling import sampling

with calibrate(trial, round2), extended_selectors(), sampling(trial):
    trial.run()
```

## 先看一次实战

![3-1 第八次部署后的回执](runs/lanes3/runs/lane-31-3/068-feedback.png)

3-1 复测中，讯使开局守中路，克洛丝向上覆盖三排，第二名狙击提前上场。夜莺的默认范围可覆盖克洛丝与三处主要阻挡位，能天使在范围外。[六局的射程和时间对照](runs/coverage/three-lanes/README.md)列出失守与成功样本。复测同时调整了位置候选、朝向、先后次序与提示，不能从三次三星推断某一项独立有效。

- 只看视频可下载 [3-1 三星演示包](https://github.com/aliensco/gui-agent-for-gaming/releases/download/arknights-cv-80-v1/demo-3-1.zip)，解压后打开 `打开3-1复盘.html`。包含八步回执和一局脱敏实录。
- 克隆仓库或解压源码后，双击 [从这里开始.html](从这里开始.html)。子页面含 [B 岗视觉验收](course/B-视觉验收表.html)、[逐步决策](runs/action-walk/index.html)、[同帧复问](runs/skill-pairs/index.html)、[80 局对照](runs/comparison/index.html)。请用本地浏览器打开 HTML，GitHub 文件页只显示源码。
- [提交用 ZIP](https://github.com/aliensco/gui-agent-for-gaming/releases/download/arknights-cv-80-v1/course-submission.zip)是冻结的课程快照，内含报告、SKILL.md、程序、事件日志和预览。单独解压后在其根目录运行 `python -B verify_submission.py`。如需替换首页，请看 [提交说明](course/提交前先读.txt)。

## 实验边界

| 试验 | 启动 | 自主通关 | 其中三星 | 失败 | 中断 |
|---|---:|---:|---:|---:|---:|
| [首轮](runs/formal28-stats/report.md) | 28 | 25 | 21 | 0 | 3 |
| [第二轮](runs/round2c-stats/report.md) | 28 | 15 | 5 | 10 | 3 |
| [固定脚本，无模型调用](runs/fixed6/summary.json) | 6 | 3 | 3 | 0 | 3 |
| [攻略规则](runs/guide9/summary.json) | 9 | 6 | 2 | 2 | 1 |
| [换防复测](runs/repair3/summary.json) | 3 | 2 | 2 | 0 | 1 |
| [边界识别复测](runs/edge3/summary.json) | 3 | 3 | 3 | 0 | 0 |
| [三路防守复测](runs/lanes3/summary.json) | 3 | 3 | 3 | 0 | 0 |

两轮的编队、关卡与操作条件有差异。第二轮训练由 2/8 胜变为 8/8 胜，[四条变体](runs/lineage/README.md)入选。冻结后在 2-4 上分轴组 2/3、交叉组 0/3，双侧 Fisher 检验 p = 0.40。现有样本没有证实协同进化提高了留出关胜率。工程复测使用已见地图并单列统计。首轮第九局保留操作者反馈的三星说明，按登记协议计中断。

## 复核与开发

Python 3.12，仓库根目录运行。第一条仅使用标准库。它读取已登记的 80 局记录、41 组同帧对照和视觉测量值，重新计算报告表格。完整测试依赖见 `requirements-gui.txt`。

```sh
python -B -m ark.paper_check
python -m pip install -r requirements-gui.txt
python -m unittest discover -v
```

| 模块 | 实现和证据 |
|---|---|
| A · 决策 | [模型接入](ark/brain.py) · [双角色仲裁](agents/coordinator.py) · [实战策略](ark/round2.py) |
| B · 视觉 | [费用 OCR](ark/real_digits.py) · [坐标](ark/round2_maps.py) · [边界拟合](ark/clip_geometry.py) · [选向复核](runs/arrow-audit/README.md) · [图像质量](runs/vision56/quality/README.md) |
| C · 交互 | [雷电与 ADB](docs/ark.md) · [部署与复拍](ark/transfer.py) · [蓝叠平台](docs/c-bluestacks.md) |
| D · Skill | [规则目录](skills/ark) · [选拔与冻结](ark/round2_select.py) · [攻略转化](docs/攻略与同帧对照.md) |
| E · 实验 | [登记与复核](ark/adb_study.py) · [报告复算](runs/paper-check/README.md) · [实验说明](docs/课程实验说明.md) |

仓库包含可运行源码、校准图、全部正式和补充事件日志、预览及选取的原始回执。完整分辨率的 4,852 张脱敏截图在 [Release](https://github.com/aliensco/gui-agent-for-gaming/releases/tag/arknights-cv-80-v1) 按局分包。查 [分包索引](course/frames-index.csv)，可按局号选取，见 [下载及校验](course/README.md)。保留分段录像的元数据，仅分发 3-1 一局视频。依赖全量视频的逐帧核验需要本地原归档。盲读标签由视觉助手提供，尚缺独立人工复标。

本分支从团队最新的蓝叠版合入实战部分，课程快照在原始版本 [1224feb](https://github.com/aliensco/gui-agent-for-gaming/tree/1224feb2361fcb9f310f6dcdbd723055d99dca0c) 上完成。上游接口和课设新增部分见[贡献边界](docs/两轮实验-代码与资料来源.md)。组员暂用 A–E，AI 辅助范围见报告。游戏画面和外部材料的权利归各自权利人。

## 实机入口与限制

[雷电联调](docs/ark.md) · [DeepSeek 配置](docs/ark-model.md) · [标定](docs/ark-calibrate.md) · [操作范围](docs/ark-device.md) · [B 岗合成自测](docs/vision.md)

实机试验采用雷电 9.1、1280 × 720 和官服演习。默认离线，`python -m ark doctor --frames` 仅做设备和采集检查。模型请求可能计费，密钥只存放在本机。操作游戏前需确认环境允许自动演习，核实关卡和编队。请勿提交登录画面、未脱敏实录、身份信息、凭据或私有课件。

## 在蓝叠上运行 DeepSeek

[Windows / macOS 操作指南](docs/gui-play.md) · [C 岗独立工具](docs/c-bluestacks.md) · [决策与预算](docs/decision.md)

- `python -m agents.play` 使用蓝叠窗口，默认只采集本地预览。`--deepseek` 开启付费看图建议，另加 `--execute` 才发送鼠标操作。先装 `requirements-gui.txt` 并按指南标定裁剪。该入口独立于 G0–G3。
- `python main.py` 仍是合成战场的双角色联调入口，默认使用离线模型。下面的步骤不会操作桌面。

## 原型联调

推荐 Python 3.12。Windows PowerShell 在仓库根目录运行以下命令，无需激活环境。

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py main.py --group G2
& $py -m unittest discover -v
```

macOS / Linux 用 `python3 -m venv .venv`，然后以 `.venv/bin/python` 代替上面的 `& $py`。

打开终端末尾的 `runs/demo/<局号>/`。应有 3 张合成 PNG、12 条事件的 events.jsonl、决策记录 decisions.jsonl 和 result.json。第一次在 [2,2] 放置标记，第二次在 [4,3] 放置标记。绿色块触发演示结算。可用 `--run-id mytest01` 固定局号，重复编号会拒绝写入。

**演示的 win 只说明流程跑通**。头像由色块代替，数值是样例，两个候选位置固定，未模拟战斗或朝向。实际演习结果见本文开头的独立实验表。禁止用 demo 数据计算作业成绩或战斗胜率。

## 认领和联调

| 岗位 | 主要维护文件 | 单独测试 |
|---|---|---|
| A 架构、双角色和模型 | main.py、contracts.py、ports.py、agents/、config.yaml | `& $py -m unittest tests.test_a tests.test_decision -v` |
| B 图像与网格 | vision/ | `& $py -m unittest tests.test_b -v` |
| C 采集和输入 | environment/ | `& $py -m unittest tests.test_c -v` |
| D Skill 和配对 | skills/、evolution/ | `& $py -m unittest tests.test_d -v` |
| E 实验与统计 | evaluation/ | `& $py -m unittest tests.test_e -v` |

看 [接口与字段](docs/interfaces.md)、[各岗第一项任务与验收](docs/tasks.md) 和 [一局样例](examples/events.jsonl)。先在自己的目录新增实现，保留 Demo 类作为同伴测试替身。A 在组装入口切换对象。接口变更同步更新字段、样例、测试，并通知调用方。

建议各自从 main 建分支，例如 `git switch -c feat/b-vision`。提交前跑一次全部测试。推送后通过 PR 合并。新增材料须经过团队核对并脱敏，严禁提交原始私有截图、密钥、私人课件与个人信息。正式接入前确认测试环境允许自动操作，限制窗口并设置紧急停止。

## 四组配置

| 组号 | 实验定义 | 离线替身行为 |
|---|---|---|
| G0 | 开局一次规划，后续不改计划 | 顺序取出初始队列 |
| G1 | 双角色反馈，无 Skill | 每帧重算可用候选 |
| G2 | G1 + 人工 Skill | 加载 P1、E1 |
| G3 | G1 + 冻结的进化 Skill | 暂用 P2、E2 演示文件切换 |

G2 和 G3 已把两份文件传到决策接口。默认 mock 不解析自然语言，结果相同是预期行为。原型之外的实机规则与冻结记录见 [规则谱系](runs/lineage/README.md)。G0 与 G1 比较整体流程，G1 与 G2 只改变是否加载小组规则。先在训练关交叉配对，再冻结并用原关、新关各测四组。训练记录与正式评测分开。
