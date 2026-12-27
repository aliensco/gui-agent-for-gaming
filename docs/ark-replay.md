# 实机部署前的离线复查

`ark.replay` 使用已经采集的单局 PNG 和 [标定向导生成的会话](ark-calibrate.md)。不启动模拟器、不发送操作、不读取 API 密钥、不调用模型，也不把离线结果写进自动通关统计。命令只能复核截图及索引之间的一致性，无法独立证明是谁操作了游戏。

## 只读采集或手动操作

保留 `ark.observe capture` 保存的整个目录，包括 `records.jsonl` 和所有 `capture-*.png`。先对照真实截图记录帧号，不查看程序预测。每个目录只放一局。可先省略 `--labels` 检查阶段识别和费用可读率，再用新输出目录复核已有标注。

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m ark.replay data/observed --session data/1-7/session.json --labels data/labels.json --out runs/manual-review
```

下面是 `labels.json` 的字段示例，数值和帧号仅说明格式。按实际观察填写，未知项目整项省略。若采样遗漏拖动或朝向阶段，不得用其他阶段的帧代替。

```json
{
  "stage": "1-7",
  "hud": [{"frame_id": 3, "cost": 12, "life": 3, "kills": 0}],
  "deployments": [{
    "before": 3, "drag": 5, "facing": 8, "after": 11,
    "operator": "芬", "tile": [2, 3], "direction": "left",
    "drag_pixel": [640, 380], "facing_pixel": [650, 379]
  }],
  "settlement": "win"
}
```

- `stage` 必须对应当前标定。HUD 使用不同原图，费用、耐久与击杀分别计正确数。重复帧或复用标定样本拒绝统计。未知按错计。
- `before`、`drag`、`facing`、`after` 分别对应动作前、拖动过程中、选择朝向时与部署完成后的帧。格位按原图左上角起的零基列、行填写。方向用 left、right、up 或 down。可选的两个 pixel 字段是人工点选的**目标格心**，单位为原图像素。误差按当地格宽计算。未提供时只报告预测位置，不声称测出了实际手势误差。
- 复用实机代码的 `load_config`、`BattleVision.inspect`、`board_for`、`points` 和 `compare_deploy`，检查原始 PNG 摘要、分辨率、时序、可支付卡片、可部署格、已验证朝向、卡片消失、新占位及落地方向。费用差单列保留，考虑自然回费。
- 只有出现了可辨识的战斗帧且最后两张不同时间的截图均识别为同一种结算，才记录 `settlement.observed` 为 win 或 loss。采集请持续到稳定结算，若中途跳页，结算会保留为空。可按同样标准提供人工结算标签。

## 已有实机执行日志

```powershell
& $py -m ark.replay runs/study/runs/实际局号 --session data/1-7/session.json --out runs/log-review
```

当目录中有 `ark.live` 的 `events.jsonl`，复查器直接从动作、拖动阶段和回执提取帧号，不允许通过外部标签替换这些动作。按标定重算起点、落点、朝向起终点，并与记录比较。需要时可另外提供不含部署列表的 HUD 与结算标签。只读采集与执行日志不能混放。

输出目录内 `frames.jsonl` 保留逐帧读数、诊断及候选，`hud.csv` 便于定位读数缺失，`review.json` 汇总动作证据、复核计数与结算。手动或只读记录标为 `manual_or_observed`，已有执行日志标为 `recorded_action_log`。两者都固定 `counts_toward_study=false`、`autonomous_win=null`、`issued_actions=0`，不会生成正式实验 `result.json`。出现来源不符、文件被改写或时序错误时，先检查原始证据，不要修改摘要。
