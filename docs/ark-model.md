# 明日方舟图文决策与计费

[DeepSeek 图像理解文档](https://api-docs.deepseek.com/zh-cn/guides/vision/)明确列出 `deepseek-flash` 的图像输入能力。本模块复用仓库的 `agents/deepseek_client.py`，向官方 Chat Completions 发送一张内嵌 PNG 与一份 JSON 战场读数。PNG 必须是已遮挡个人信息的游戏内容区。模型回包只产生候选，鼠标权限留在本地。

## 三步检查

1. 运行 `python -m unittest tests.test_ark_brain -v`。测试使用模拟传输和临时 SQLite 账本。通过仅说明本地协议、费用限制与异常分支符合预期。
2. 将自己的 API 密钥置于本机 `DEEPSEEK_API_KEY`，避免把密钥写入仓库或聊天。也兼容旧客户端支持的本机密钥位置。执行 `python -c "from ark.brain import Brain; print(Brain('B').preflight())"` 只检查模型列表，不发送图片。
3. 需要验证真实图文能力时运行 `python -c "from ark.brain import probe; print(probe())"`。会提交一次可能计费的视觉请求。输入是六个随机色块，预期顺序不发给模型。仅 `ok` 为真且 `actual` 与 `expected` 对应，才通过该项。通过这一项仍需在获准的客户端环境中验证真实部署。

## 一局一份状态

| 组别 | 发送与决策时机 | 本地约束 |
| --- | --- | --- |
| A | 首张有卡片的战斗帧，一次请求返回有序部署列表 | 费用不足时等候，同一动作收到确认后才推进。列表耗尽后只观察结算 |
| B | 有可行候选时由单个模型重新观察并选一个动作 | 无法部署时返回等待，不替换战术 |
| C | 空间、费用两个请求并行，均不加载角色 Skill | 按费用角色的优先顺序与保留额筛选空间候选 |
| D、E、F | 与 C 相同，分别加载初版、单独优化、共同优化的两份 Skill | 两份文本在构造时锁定，逐次记录其摘要 |

每局创建 `Brain(group, p_text, e_text, max_calls=20, timeout=15)`。对每个新帧调用 `decide(png, frame_id, state, board)`。状态来自 `BattleVision.inspect`，棋盘含 `legal`、`description`、`ranges`，也可传 `centers` 和 `frame_sha256`。并发角色共享同一 PNG 快照。仅发送白名单字段及最近三次已确认落点。相邻回合帧号必须递增。每份可用答复需准确返回本次帧号，按 [JSON Output](https://api-docs.deepseek.com/zh-cn/guides/json_mode/) 格式严格检查。

实机棋盘还提供 `directions`，仅允许已登记方向证据的格位和朝向组合。空名单会在付费调用前被拒绝。返回动作仅限部署与等待。收到部署动作后，执行器必须用最新画面复核窗口、姿态、费用、头像与合法格。若输入前已明确拒绝，调用 `discard(action)` 取得下一次观察资格。若输入后已通过新画面确认，调用 `confirm(action)`。结果未知时停止，不准调用 discard 重试。格式错误或超时抛出 `BrainError`，记录脱敏后的 `.trace`。目前没有开放开技能或撤退触控。

## 费用与审计

[模型价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)可能调整。当前账本按高峰时段、未命中缓存估算，每个输入 token 计 2 微元、输出计 8 微元。每次最多生成 768 个 token。发送前为最坏情况暂留 2.103296 元，双角色至少需要两笔可预留空间。全局账本上限沿用仓库的 100 元，单局还有独立请求数限制。未按缓存折扣调整，实际扣款以平台为准。

每个回合记录 `image_sha256`、`context_sha256`、角色答复、耗时和已知费用。已有用量但输出截断仍计入已知费用。超时或网络中断而缺少用量时，`unresolved_usage` 标注相关角色，账本保留未结算预留或由在途请求稍后结算。不得把未知费用当成免费调用。规则变异单独使用 `ark.study` 的 `--ask-model` 开关，单次发送指定训练关失败截图和允许修改的范围，候选需另行复核。
