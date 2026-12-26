# 接口 v1

以 [contracts.py](../contracts.py) 为字段定义，以 [ports.py](../ports.py) 为调用签名。传 Python 字典，日志一行一个 JSON。查看 [完整样例](../examples/events.jsonl)。各人实现方法时只返回业务字段，主循环和 RunLog.emit 补齐公共字段并调用 check。多余字段、非法方向、负坐标会报错。

## 一局中各调用的先后

1. D 的 `load_policy(group, spec)` 返回策略信息和按空间、费用排列的两段文本。A 调用 `log.emit("policy", **spec)` 写入第一条记录。
2. C 的 `capture(folder, frame_id)` 在局目录保存当前内容区图像。A 包成 frame，交 B 的 `analyze(folder, frame)`。B 可直接用 `folder / frame["image"]` 打开图。A 绑定 frame_id 生成 state。
3. A 的 `decide(frame, state, policy, skills)` 返回 type 和参数，主循环负责生成 action_id 和绑定 frame_id。真实异步调用还要检查响应所属原帧，不能给旧答案换上新编号。
4. C 的 `execute(action, state, vision)` 调用 B 的 `grid_center(calib_id, tile)`，返回 sent、wait 或拒绝原因。主循环再采一帧并识别。C 的 `verify(action, after, sent)` 返回 (status, reason)。A 写 receipt。停止指令由主循环直接确认，不操作鼠标。
5. E 的 RunLog 将终态写入 result.json 并追加到 events.jsonl。D 从同关同代分组结果调用 `scores(rows)`。对局中断也要保留记录。

## 消息字段

所有消息均含 `run_id`、`event` 和相对局开始的 `t_ms`。时钟单位毫秒，可同毫秒发生多条事件，以文件顺序为准。未知读数填 null，不能用 0 代替。

| event | 生产 → 消费 | 内容 |
|---|---|---|
| policy | D → A、E | group、generation、p_id、e_id、paths。G0/G1 版本为 null，路径为空。路径相对仓库根目录 |
| frame | C → B、A | frame_id、image、size=[宽,高]、view。image 相对局目录 |
| state | B → A、C | frame_id、cost、cards、occupied、calib_id、phase、life、kills。cards 元素含 name、available、center、cost |
| action | A → C | action_id、frame_id、type。deploy 要 operator、tile、direction。skill 和 retreat 只带 tile。wait 和 stop 不带参数 |
| receipt | C → A、E | action_id、after_frame、status、reason。ok 已验证，rejected 未执行，unknown 无法确认。sent 不能当作成功 |
| result | E → D | group、stage、p_id、e_id、outcome、life、kills、manual、log、mode。胜负和中断为 win/loss/interrupted，人工接管另记 manual |

格位 tile=[列,行]，左上 [0,0]，向右向下递增。center 和格心均为内容区像素 [x,y]。B 负责视角和标定，C 只转换一次桌面位置。方向为 up/down/left/right。模拟驱动仅实现 deploy、wait、stop，其他类型会拒绝。

## 用样例独立调试

先运行一次 `python main.py --group G2 --run-id local01`（在已激活环境中）。下面的代码可放在仓库根目录执行。

```python
import json
from pathlib import Path
from contracts import check

folder = Path("runs/demo/local01")
rows = [
    check(json.loads(line))
    for line in (folder / "events.jsonl").read_text(encoding="utf8").splitlines()
]
policy, frame, state, action, after_frame, after_state, receipt = rows[:7]
assert frame["frame_id"] == state["frame_id"] == action["frame_id"]
assert action["action_id"] == receipt["action_id"]
assert receipt["after_frame"] == after_state["frame_id"]
```

联调排错时，先按 run_id 找局，再按 action_id 找回执，最后对照前后 frame_id。若视觉识别不确定，保留原图索引并返回未知。若驱动未能确认，停止重复操作。正式实现中一局只开一个日志写入者，异步角色把结果交给 A 汇总。
