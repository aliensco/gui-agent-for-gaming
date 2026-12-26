# A 岗位联调

直接对接蓝叠的独立入口见 [实机看图指南](gui-play.md)。本页介绍 main.py。请在仓库根目录运行。以下两种模式都只操作合成战场，不控制游戏。

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py main.py --group G2
& $py -m unittest tests.test_a tests.test_decision -v
& $py main.py --budget
```

## 接入 DeepSeek

只有显式运行 `& $py main.py --backend deepseek --group G2` 才会把本次合成 PNG、战场状态、角色提示和对应 Skill 发到 DeepSeek 官方 API。会产生费用。程序先检查 /models，失败时拒绝切换成模拟推理。401 表示当前凭据未通过认证，先确认开放平台的 API 密钥有效。不要分享密钥或截屏展示配置文件。

密钥优先级为进程环境变量 DEEPSEEK_API_KEY、仓库根目录 .env 里的同名变量、当前用户 DeepSeek Harness 的 ~/.dsh/.credentials.yaml 中 refs.DEEPSEEK_API_KEY。只选第一个非空值，不读取 Harness 登录令牌用于推理。修改 .env 前注意环境变量优先。不要把密钥写入 config.yaml、.env.example 或版本库。

## 两个角色怎样协作

- G0 仅在第一次观察时请求一次计划。后续按顺序取出候选并检查可执行性，不追加模型请求。
- G1–G3 在同一帧并行请求两个角色。空间角色返回有序的干员、格位及朝向候选。费用角色只返回干员优先级、最低预留费用和是否等待。G1 不传 Skill。G2、G3 分别传入 D 维护的对应文本。
- 先尊重费用优先级，再按空间候选顺序过滤缺卡、费用不足、格子占用和越界。若两边无共同干员但仍有可行人选，同一决策时限内最多让空间角色补选一次。无合法结果就等待。两次角色请求与补选共享 config.yaml 的决策时限。
- 返回值必须符合 agents/roles.py 的字段定义和当前帧号。过期、解析失败和超时不触发部署，停止继续付费。超时的底层 HTTP 请求可能仍在结束过程中，其输出不会参与下一步操作。
- 本轮仅决定 deploy、wait、stop。合成地图的合法格、预设敌人方向来自 config.yaml。接入真实环境时需用 B 的实时标定、可部署区域替换。C 在动作落地前仍需复核最新帧。实际战斗技能与撤退未接入。

## 日志

每局在 runs/demo/局号 下另存 decisions.jsonl。按 run_id 和 frame_id 关联 events.jsonl。roles 包含简短建议与用量，rejected 记录过滤原因。若有补选，initial_spatial 保存首次建议，roles.spatial 保存补选。错误或超时时以本地预算账本为准，决策日志不保证收齐超时任务的用量。

## 100 元预算

[官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)与[视觉输入](https://api-docs.deepseek.com/zh-cn/guides/vision/)供复核。限 deepseek-flash，每次最多 768 输出 token。按每百万 token 输入 2 元、输出 8 元估算，忽略缓存和时段优惠。计价规则变化时需要先更新 agents/budget.py。

- 本地 Windows 用户的多个运行进程共用 %LOCALAPPDATA%/gui-agent-for-gaming/deepseek.sqlite3，单位为百万分之一元。累计上限为 100 元，不按单局重置。不是平台级扣费限制，其他机器、其他程序和账本删除后的调用不在范围内。
- 每笔发出前用 SQLite 写事务预留 2.103296 元，覆盖 1,048,576 输入和 768 输出 token。未用完的部分在返回有效 usage 后释放。并发的两个角色各自预留。剩余额度不足时可能提前停止。
- 网络失败或用量丢失会保留该笔预留。用 --budget 查看保守估算与未结算笔数，核对官方用量后再处理异常。不要直接删除账本。mock 测试使用临时数据库，不动本地账本。
