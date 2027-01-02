# 核对一次自主重试

这份补充实验使用 DeepSeek 单指挥和 MuMu 官服演习。模型决定阵容、部署人选、位置、朝向和等费目标，执行器负责识图、暂停、输入与回执，按已有规则触发可用主动技。每队首次编队后人工核对卡栏和费用，有歧义时按实拍校准。没有人在战斗中替模型下人。原报告的 80 局单独统计。

## 先抽禁，再选十二人

从账号扫描记录中的 346 名干员开始，用种子 `201344990425897` 排序后固定禁用 173 名。剩下 173 名里，技能资料和当前执行器能支持的有 93 名，模型分别为三关选足 12 人。没有对每场重新抽签。分组表中的 `full` 是另测的原自选队，组队时开放 346 名，其中 162 名可供模型选择。

```python
from ark.draft_pool import split, check_draft

pool = split(owned_names, seed=201344990425897)
candidates = [n for n in pool["allowed"] if usable_skills.get(n)]
check_draft(pool, candidates, chosen_names)
```

这里的三个输入分别是持有名单、现有执行器能操作的技能表、模型给出的名单。技能另按选人原图核对。发布的 [teams.json](teams.json) 只列实际编队和技能号，省略完整持有名单和账号标识。

## 逐项对照

| 组别 | 对照 | 本次变化 |
|---|---|---|
| base | 同队起点 | 原单指挥自主部署，不读本队以前的演习 |
| geo | base | 逐方向旋转常态射程，给出当帧合法的交火区或可见友军覆盖候选。对无效格子或明显落空的提案最多复问一次 |
| lanes | base | 分别列出并排蓝门正面的可拦格和可见阻挡。拐弯、双向入口或地形不明时保留未知 |
| early | base | 用本队对照局前四分之一击杀内第一次耐久下降和空位回升，提示模型提前考虑分路与续航 |
| early+flow | early | 从同一对照局的原始图像判断疑似先失守的并排蓝门，前六手内补充这一路的提示 |
| early+rush | early | 对照上回首次掉耐久前下了几人，逐路给出当前仍缺阻挡的位置 |
| early+rush+check | early+rush | 剩余可部署手数不多于缺口时，若提案未补位，允许同帧再答一次 |
| transfer | base | 参考同账号**另一支自选队**的历史三星，把当前队缺失的人选换成匿名分支提示，由模型选替代 |
| win | base | 读取**同关、同队、同技能、同标定**的自主三星，按本局已确认动作提示下一手 |
| win+align | win | 首答偏离已验证的下一手时，带上人选、坐标、朝向或缺费量，在同一张图上复问一次。最终动作仍由模型选择 |

各组都排除了同关外部作业和人工示范。`transfer` 与 `win` 有同关自有实战经验，应与无记忆组分列。统计包括所有有结算的局次。校准局没有模型决策，控制中断保留在表中但不计作输赢。

## 怎样核对三星复用

旧复盘会从有效局里取最近一局和击杀、剩余耐久较好的一局，着重调整早期失守和后续部署。新入口先验收来源、队伍与两张三星结算裁剪，只从成功回执读取人、格和方向。后续失败不覆盖旧三星。提示只在已落地顺序、剩余部署位、耐久和当前手牌、可用格和方向相符时出现，费用不足则提供等费建议。历史击杀与费用供模型参考，执行器仍逐步验收。

在仓库根目录安装 `requirements-gui.txt` 后运行下列命令，两个入口都不需要模拟器、账号或模型密钥。

```sh
python -m evolution.d_rehearsal
python -m evolution.d_retry_report
```

第一条检查 [H7-4 历史样本](sample/replay.json) 的结算图和 13 次部署。样本按成功动作选帧，只保留当时相关手牌和合法格，能检查原动作在当帧是否可执行。它不能证明重打一局会选出相同动作。第二条核对截图摘要、名单数量、实际部署记录和来源，按组重算有效局、通关和三星，再从两个原始画面复算门前运动方向。动作和结算是已验收的实机摘录，无法用这些摘录重建所有中间帧。

[逐局数据](trials.csv) 中 `last_kills` 是末次可读战斗画面的击杀数，可能早于结算。`first_loss` 记录第一次耐久下降时的击杀数。`hints` 是收到重试提示的决策数，`rechecks` 是其中触发三星复问的次数。`followed` 是从第一手起连续相同的人、格和方向数，换人即停止计数。所有部署详见 [actions.json](actions.json)，用日志摘要关联。`geometry` 是实际发送过覆盖候选的决策数，`reviews` 单独计算因常态射程落空而复问的次数。`failed` 只统计部署失败，`skills` 统计确认成功的主动技，`unconfirmed_skills` 统计未确认的开技尝试，不能直接认定技能没有生效。`flow_hints` 统计实际收到上次失守方位提示的决策数。动作、截图和星级可以分别核对。

## 接到单指挥

实机扩展组和公开分支都调用 [winning_line.py](../../ark/winning_line.py) 的下一手判断与复问函数。扩展组有点名等费字段，原仓库的 B 组只接受候选列表，所以另附 [MemoryBrain](../../evolution/d_memory_brain.py) 将等费表示为空列表。这一层适配经过离线测试，实机成绩取自扩展组。

```python
from evolution.d_memory_brain import MemoryBrain
from evolution.d_rehearsal import Conditions, Victory

key = Conditions.for_team(stage, account_hash, draft_hash, calibration_hash, gear)
records = [Victory.read(folder, key, receipt) for folder, receipt in audited_games]
brain = MemoryBrain(key, records, review=True, client=client, max_calls=max_calls)
action, trace = brain.decide(png, frame_id, state, board, condition=key, slots=slots)
```

每局创建一个实例。上面的变量来自现有识别器和审计器，`audited_games` 只接收已验收的原始记录。每项的 `receipt` 包含当时的条件对象 `condition`、日志摘要 `log`、`status`、`stars`、`decisions`、`autonomous` 和 `external_reference`，须从历史局生成。旧队不能套用当前条件。没有合格记录时照常自主决策。执行器只在观测到确认回执后调用 `brain.confirm(action)`，输入前拒绝则调用 `brain.discard(action)`，不要把模型首答写入在场名单。`review=False` 关闭偏差复问。每次复问单独计次和计费。

实机驱动还依赖本机账号扫描、标定、识别模板和演习工具。开局复盘也可单独接到 B 组，调用 `Opening.read(folder, key, receipt, lanes=lanes, center=center)`，将结果传给 `MemoryBrain` 的 `opening` 参数。这里 `lanes` 来自 `gate_lanes.fronts`，`center` 将格坐标映射到屏幕像素，省略这两个参数即可关闭方位提示。有本队三星时优先参考三星。分支未更改正式评测配置。

H5-4 静态地形来自 [MAA 的公开地图数据](https://github.com/MaaAssistantArknights/MaaResource/blob/main/resource/Arknights-Tile-Pos/hard_05-04-obt-hard-level_hard_05-04.json)，敌人总数对照 [PRTS 关卡资料](https://prts.wiki/w/H5-4_%E7%82%BC%E7%8B%B1%E8%A1%8C%E5%8A%A8-4) 和演习开场 HUD。重试提示只取模型自己打过的画面与日志，没有读取这关的通关解法。
