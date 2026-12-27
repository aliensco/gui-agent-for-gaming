# 从实机记录复算报告中的数字

在完整包或提交版根目录执行 `python -B -m ark.paper_check`。Python 3.11 以上即可。它只读本地表格、日志和文件摘要，将复算值逐项与 [tables.json](tables.json) 比较。可另行指定一个不存在的输出目录，例如 `--out review/tables`。提交版的 `python -B verify_submission.py` 已包含这一步。

|报告位置|输入|输出字段和分母|
|---|---|---|
|表 3|[早期帧](../vision56/frames.csv)、[卡片](../vision56/cards.csv)、[中后期帧](../hud-followup/predictions.csv)|vision 按不同图像摘要统计五项非空目视读数。编队页只用于场景负例。卡名召回分母含未建模板的干员|
|第 3 页的敏感性检查|[变化条件预测](../vision56/quality/predictions.csv)、[校正后预测](../vision56/normalize/predictions.csv)|sensitivity 按输入像素摘要逐条配对，复核正确、读错、拒识和五项全对的数量。各条件使用同一批画面|
|表 4|[授权及选向记录](../ark-coordinates/coordinates.csv)|geometry 分开列出授权、有选向帧、可计算的偏移和最终确认。中位数与 P95 只用可测偏移|
|第 4 页的朝向复核|[逐次箭头](../arrow-audit/shape/pairs.csv) 与各局日志|directions 按首个选向的实际派发计数，核对代码摘要、视频摘要、动作、时间和局部图，再统计读到数与相符数。没有派发的三次不含在内|
|表 5 和表 9|单局 result.json 与 events.jsonl|by_group 按方法、关卡分组。2-2_seconds 为从首次 battle 到第 1、3、8 个成功 receipt 的中位秒数，仅算明确对比的固定脚本和攻略组|
|表 6|[抽样登记](../skill-pairs/pairs.json)、[反序登记](../skill-pairs/repeat/pairs.json) 和两轮 responses|paired 按结构化动作判等。wait_ids 保留两轮等待帧的编号。四次回复不全的帧不计稳定差异|
|表 7a、7b|[变体登记](../lineage/rules.csv)、[选拔明细](../lineage/scores.csv) 和训练局结果|mutation 核对四个提案和触发帧。F2_life 给出四个配对的末次可读耐久。各行各列除以满值 5 后求平均|
|表 8|每轮两个组各三局 test|held_out 中 E_F 依次是 E 胜、E 未胜、F 胜、F 未胜。固定行列和后枚举所有可能的 2×2 表，累加概率不大于观测表的项，得到双侧 Fisher 精确检验值|
|表 10|登记表和唯一事件摘要|cohorts 按轮次列胜、负、中断与三星。没有可核验结算的启动局留在分母里。原始两轮和补充复测不合并评分|
|附录 F|[逐帧预测](../pressure-audit/pose-classifier/predictions.csv)|classifier 分别核对原始模板、镜像、时间猜测和局部分类的正确数|

## 读数的限制

- 每局开始时间、首个战场事件和一条动作的观测时刻是不同的零点。正文与附录按图注明时间基准。实际操作期间的倍速、截图间隔和网络等待都会影响墙钟时间。
- 不同局的同一个画面可能相似，组内共享关卡与编队。p 值用于描述预定小样本比较，不把同一局的多次部署当作独立胜负。
- 每个组的 cost_micro_cny 是程序按登记单价和可见用量计算的微元金额。复询的 paired 和四次改写的 mutation 另外列出。这些数不含调试和其他早期调用，也不能核对平台优惠或完整账户账单。
- 轻量复算能核实素材绑定与表格算术。判断标签是否正确仍需看原图。看完原图后再换人重标，才能得到独立核验。
