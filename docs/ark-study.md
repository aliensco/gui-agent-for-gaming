# 明日方舟实战对照与协同进化

本模块把每次演习登记为一个不可重复使用的局号。新建实验只会生成计划，所有统计都从实机程序保存的原始结果读取。合成画面、浏览器对局、测试夹具及模型自己描述的结局都不能作为本实验成绩。实验条件 A–F 与组员分工 A–E 无关。

## 1　登记关卡和预算

在仓库根目录安装依赖后，用 PowerShell 指向同一套 Python。以下关卡名仅为命令示例，应替换为有权测试、已解锁且已有真实标定的关卡。保留一张尚未用于课程对照和调参的独立测试图。

```powershell
$py = ".\.venv\Scripts\python.exe"
$root = "runs/ark-study"
& $py -m ark.study init $root --train 1-7 --transfer 1-8 --holdout 2-1 --model deepseek-flash --seed 2026
& $py -m ark.study list $root
```

`study.json` 锁定地图、组别、模型、试验次序与四份初始 Skill 的全文。种子只用于打乱试验次序，不改变游戏内容。按 `schedule.csv` 读取局号、角色候选和执行状态。pending 表示待执行，locked 表示需先完成上代筛选或冻结。未启动的局位于 missing 中。初始没有任何实机成绩。

| 局号 | 地图 | 谁做决定 | 主要比较 |
| --- | --- | --- | --- |
| base-A | 原关 | 只用开局图规划，后续可拒绝过期动作，不另选战术 | A 对 B 检查使用新图重规划的作用 |
| base-B | 原关 | 单角色根据新图逐步调整 | B 对 C 比较角色协作 |
| base-C | 原关 | P 选位，E 选干员与费用，均不加载小组 Skill | C 对 D 检查初版 Skill |
| base-D | 原关 | 双角色，加入 P1 与 E1 | 原关加载初版 |
| transfer-C、transfer-D | 迁移关 | 沿用原关 C、D，D 仍使用 P1 与 E1 | 比较同一组规则的迁移 |
| E1-*、E2-* | 原关 | 每代分别比较两个 P 和两个 E，对方固定为原版 | 两代共 8 局 |
| F1-*、F2-* | 原关 | 每代两条轴全交叉 | 两代共 8 局 |
| test-E1 至 test-E3、test-F1 至 test-F3 | 留出关 | 同时冻结 E、F 后各独立 3 局 | 比较独立优化和协同进化 |

优先跑前六局。若执行器还不能稳定部署，保持其余 22 局为待做。不要消耗其他资源替代演习。全组使用同一模型、调用次数上限、时限、自然回费容差和动作时效。相同关卡还要保持标定文件、参考图、拖动距离一致。阵容、练度、倍速和客户端版本由组员对照开战画面与现场记录核验。程序不能替人判断是否使用了相同阵容。

## 2　一次演习与证据复核

需在获准自动化的环境中完成登录、选关、固定阵容、关闭代理指挥，并停在已标定的演习确认页。下例只启动一个指定局号。程序将向配置的远端模型提供决策截图，可能产生 API 费用。先确认本次授权、画面脱敏和剩余预算。手势和录制见 [雷电设备说明](ark-device.md)。

```powershell
& $py -m ark run --study $root --slot base-D --config data/ark/session.json --one-practice
& $py -m ark.study verify-media $root base-D
& $py -m ark.study report $root
```

每局目录为 `$root/runs/局号/`。核对 `ticket.json` 的角色正文和配置摘要，检查 `events.jsonl` 中的原图、提案、重新授权、动作与回执。视频为 `run.avi`，原始采样时间见 `video.jsonl`，鼠标事件见 `pointer.jsonl`。录像以恒定播放帧率写入，采样不足的时隙保持上一幅图。不得将编码帧率写成实际采集帧率。

`verify-media` 离线解码完整录像和决策截图，检查顺序、尺寸、时间索引、手势按下与松开、模型输入摘要及末次结算图。它列出 `confirmed_trace` 中每次已确认部署对应的提案帧、复读帧和反馈帧。若第二次模型调用使用了第一次确认之后的新图，且两张输入摘要不同，`new_image_replanned` 才可能为真。A 组复用开局计划，不满足二次模型决策条件。此标记不能证明画面真实性或战术因果，组员仍需查看原始录像、结算图和接管记录。

启动后的失败、超时、录像故障和人工接管保留在分母。已创建局目录却没有 result.json 时显示 incomplete-folder，须核实该局是否已点击开始，不能静默删除或用另一次成功的演习替代。未排清此类缺局前不发布完整成绩。

## 3　两代筛选

第一代按表中打乱的顺序完成 8 局。E 组 E1-P0、E1-P1 仅对 P 计分，搭档固定费用 E1。E1-E0、E1-E1 仅对费用角色计分，搭档固定空间 P1。P1 与费用 E1 实际配对两次，必须是两次独立演习。F 组 F1-00、F1-01、F1-10、F1-11 形成四个组合，各候选都与两个搭档共同评价。

```powershell
& $py -m ark.study rank $root E 1
& $py -m ark.study rank $root F 1
```

两条轴分别排序。依次比较自主胜局比例、胜局平均耐久占比、败局平均击杀进度和无效操作总数，最后一项取较小者。缺失数值不会补零，任何候选缺少该项时两边均略过该次级指标。首代平手取较小编号，第二代平手保留父版。接管与中断不进入胜负状态均值。

### 一次受控变异

先回看首代训练记录，区分识别、执行、时延或策略失误。只有无接管且发生失败或可核实漏敌的首代训练局能提交。只接受此局 `proposal.input_image` 实际提交给模型的 PNG 路径及相同摘要。不要改成录屏截帧或未遮挡原图。示例的局号和路径需按实际失败记录填写。

```powershell
$slot = "F1-00"
$frame = "frames/00012-masked.png"
& $py -m ark.study propose $root P $slot $frame --reason "按录像填写可见的策略失误" --out "$root/review-draft.json"
```

上条命令只导出待审上下文。确认截图已脱敏且归因准确后，在允许使用付费模型时显式加 `--ask-model` 并另选新文件名。若使用独立密钥文件，在该命令上另加 `--key-file` 与本地路径，勿将密钥文件放入项目或提交包。模型只能从该轴预先给定的候选排序行中选择一条，并写出可见理由和预期影响。触发条件、备选规则和退出行为不变。输出为空或证据不足时不采纳。不得将模型自由文本拼进执行指令。

```powershell
& $py -m ark.study propose $root P $slot $frame --reason "填写复核后的策略失误" --out "$root/F-space.json" --ask-model
```

对另一角色或 E 组重复相同审查，保持决策与变异模型一致。审核通过后各组只运行一次 advance。以下用 `$reviewer` 表示实际完成复核的组员代号。没有对应证据时省略 `--spatial` 或 `--resource`，该轴沿用父版和另一初始候选。没有变异就不能宣称验证了规则更新的增益。

```powershell
$reviewer = Read-Host "复核人代号"
& $py -m ark.study advance $root E --reviewer $reviewer --spatial "$root/E-space.json" --resource "$root/E-fee.json"
& $py -m ark.study advance $root F --reviewer $reviewer --spatial "$root/F-space.json" --resource "$root/F-fee.json"
& $py -m ark.study list $root
```

`E-next.json`、`F-next.json` 保存首代成绩摘要、复核人、父子对应关系、实际建议及候选全文，已有文件拒绝覆盖。第二代索引 0 表示父版、1 表示挑战者。E 组固定搭档始终使用原始 P1 或费用 E1。第二代再分别完成四个对应局号，然后执行冻结。

```powershell
& $py -m ark.study rank $root E 2
& $py -m ark.study rank $root F 2
& $py -m ark.study freeze $root E
& $py -m ark.study freeze $root F
& $py -m ark.study list $root
```

两组都冻结后才开放留出槽位，使用新关的实际标定配置各跑三局。禁止从迁移关或测试关提取变异依据。运行 `report` 重新生成 `episodes.csv`、`groups.csv`、`report.md` 和 `report.json`。按全部启动局计算自主胜率、完整结算率、首次部署成功率，另列接管、中断、调用均值、时长及确认费用。费用以人民币微元记录，局间变异费用见建议的 usage 和预算账本。先报告实际分子和分母，再说明失败病例。样本少时不能据此宣称稳定收敛或普遍优于另一组。

## 4　离线回归

```powershell
& $py -m unittest tests.test_ark_study -v
```

测试仅写临时目录，以模拟传输覆盖模型建议接收和人工复核边界，以短测试录像检查时轴、缺帧、原图摘要和手势。不会连接设备或请求模型，不能作为实战数据提交。
