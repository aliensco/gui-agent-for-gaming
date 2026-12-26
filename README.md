# 明日方舟 · 多模态 GUI Agent 课程项目

## 在蓝叠上运行 DeepSeek

[Windows / macOS 操作指南](docs/gui-play.md) · [C 岗独立工具](docs/c-bluestacks.md) · [决策与预算](docs/decision.md)

- `python -m agents.play` 使用蓝叠窗口，默认只采集本地预览。`--deepseek` 开启付费看图建议，另加 `--execute` 才发送鼠标操作。先装 `requirements-gui.txt` 并按指南标定裁剪。该入口独立于 G0–G3。
- `python main.py` 仍是合成战场的双角色联调入口，默认使用离线模型。下面的步骤不会操作桌面。

## 第一次运行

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

**演示的 win 只说明流程跑通**。头像由色块代替，数值是样例，两个候选位置固定，未模拟战斗或朝向。真实 OCR、实机鼠标、种群变异与实测分析由各岗位接入。禁止用 demo 数据计算作业成绩或战斗胜率。

## 认领和联调

| 岗位 | 主要维护文件 | 单独测试 |
|---|---|---|
| A 架构、双角色和模型 | main.py、contracts.py、ports.py、agents/、config.yaml | `& $py -m unittest tests.test_a tests.test_decision -v` |
| B 图像与网格 | vision/ | `& $py -m unittest tests.test_b -v` |
| C 采集和输入 | environment/ | `& $py -m unittest tests.test_c -v` |
| D Skill 和配对 | skills/、evolution/ | `& $py -m unittest tests.test_d -v` |
| E 实验与统计 | evaluation/ | `& $py -m unittest tests.test_e -v` |

看 [接口与字段](docs/interfaces.md)、[各岗第一项任务与验收](docs/tasks.md) 和 [一局样例](examples/events.jsonl)。先在自己的目录新增实现，保留 Demo 类作为同伴测试替身。A 在组装入口切换对象。接口变更同步更新字段、样例、测试，并通知调用方。

建议各自从 main 建分支，例如 `git switch -c feat/b-vision`。提交前跑一次全部测试。推送后通过 PR 合并。不要提交真实帧、录像、API 密钥、课件或个人信息。正式接入前确认测试环境允许自动操作，限制窗口并设置紧急停止。

## 四组配置

| 组号 | 实验定义 | 离线替身行为 |
|---|---|---|
| G0 | 开局一次规划，后续不改计划 | 顺序取出初始队列 |
| G1 | 双角色反馈，无 Skill | 每帧重算可用候选 |
| G2 | G1 + 人工 Skill | 加载 P1、E1 |
| G3 | G1 + 冻结的进化 Skill | 暂用 P2、E2 演示文件切换 |

G2 和 G3 已把两份文件传到决策接口。默认 mock 不解析自然语言，结果相同是预期行为。正式实验前 D 要填写真实冻结版本。G0 与 G1 比较整体流程，G1 与 G2 只改变是否加载小组规则。先在训练关交叉配对，再冻结并用原关、新关各测四组。训练记录与正式评测分开。
