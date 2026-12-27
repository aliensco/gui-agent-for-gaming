# 课程证据与下载

[报告](report.pdf) · [实机运行记录](trace.pdf) · [五分钟演示指南](答辩演示指南.md) · [B 岗视觉验收](B-视觉验收表.html) · [Release 下载页](https://github.com/aliensco/gui-agent-for-gaming/releases/tag/arknights-cv-80-v1)

## 按需要取材料

|目标|下载与操作|
|---|---|
|离线查看 80 局对照|解压 [course-submission.zip](https://github.com/aliensco/gui-agent-for-gaming/releases/download/arknights-cv-80-v1/course-submission.zip)，打开 `从这里开始.html`。在解压目录内执行 `python -B verify_submission.py` 即可复核提交快照。|
|查看八次部署及结算|解压 [demo-3-1.zip](https://github.com/aliensco/gui-agent-for-gaming/releases/download/arknights-cv-80-v1/demo-3-1.zip)，打开 `打开3-1复盘.html`。只含这一局录像与对应步骤。仓库里的 [3-1 页面](3-1-三星复盘/index.html) 在没下载视频时显示封面和八步说明。|
|重新填写提交版本|用浏览器打开 [报告可填版](../verification/报告可填版.html)。按 [提交前先读](提交前先读.txt) 在本机生成个人版本。核对组员真实贡献，姓名学号请留在本地。|
|复算报告|在源码根目录运行 `python -B -m ark.paper_check`。原始事件、分组和盲标表已随仓库提供，复算只用 Python 标准库。|
|复核 B 岗|打开 [B-视觉验收表.html](B-视觉验收表.html)。[22 条费用样本](B-留出关费用明细.csv) 可逐项核查。重新生成使用 `python -B course/b_evidence.py`。|

## 按局取原图

[分包索引](frames-index.csv) 的 study 表示试验批次，slots 用竖线分隔局号。每份 ZIP 都能独立解压，含对应局的脱敏 PNG 及文件摘要。全部共 36 份，覆盖 80 局、4,852 张图片。相同局号在两个批次中可能重复，检索时需同时匹配 study 和 slot。

例如查第二轮 `test-F2`，在索引中定位 study 为 `round2c` 且 slots 包含该局的行。到 [Release](https://github.com/aliensco/gui-agent-for-gaming/releases/tag/arknights-cv-80-v1) 取这一行的文件，放到本地空目录。先在源码根目录运行以下命令，Python 3.11 或更高版本即可。把参数换成实际下载目录。

```sh
python -B course/check_frames.py ../downloads
```

只核对已下载的批次。增加 `--all` 会要求全部分包齐全。工具按索引核对字节数、ZIP 摘要、每张图摘要、图数与局号，不覆盖或写出任何图片。解压到独立目录即可按 `runs/<批次>/runs/<局号>/` 查找。课程快照中的预览为 WebP，与全分辨率 PNG 分开。

## 版本与范围

- 本仓库保留上游蓝叠工具和雷电接入。原提交 ZIP 固定于演习完成时，SHA-256 为 `d942371c8b7f4933c3bf9f2de199143d4aad59558b3f26b7158745db806d3654`。两版的账号配置均由使用者在本机提供。
- [核验结果](核验结果.txt)、[文件校验](文件校验.txt)与 [核验记录](核验记录/) 针对最初的本地归档。原始完整归档含多个分段视频，GitHub 只选取 3-1 一局，其余录像不分发。部分早期调试材料与外部攻略图也不分发。需要这些材料的专项测试会跳过，`--deep` 不适用于当前下载版本。
- 公开快照保留原始计分、中断及异常说明。演习仅用于授权环境内的课程研究。游戏内容归原权利人，外部资源见 [资料与代码来源](../docs/两轮实验-代码与资料来源.md)。
