# 离线地图目录与 AUE 关卡验证

[浏览地图](catalog/地图目录.html) · [关卡索引 CSV](catalog/关卡索引.csv) · [候选 ID](catalog/candidate-ids.json) · [筛查方法](catalog/说明.md)

先下载或克隆本分支，在浏览器中打开 `offline/catalog/地图目录.html`。GitHub 文件页只显示 HTML 源码。地图本身可离线查看，点击「来源」才会访问 GitHub。分类页可以搜索关卡编号或名称。

[任务设计讨论稿](task-design.md) 讨论如何筛选高难关卡、让 Agent 自主编队，以及如何区分选人和部署带来的收益。

## 这批数据能做什么

| 检查 | 通过数 | 含义 |
|---|---:|---|
| 地图可视化 | 4,256 | 4,153 份国服地形和 103 份 MAA 补图，变体可能共用布局 |
| AUE 内容提取 | 3,175 | 保留原始相对路径，避免同名关卡互相覆盖 |
| 引擎短测 | 476 | 普通难度走完 30 帧，未报告未覆盖项 |
| 空跑对照 | 405 | 不部署时在 9,000 帧内失败 |
| 部署与结算 | 402 | 芬或克洛丝至少一人确实登场，并在时限内结算 |

402 个候选包含 103 个主线目录条目，按简化地形有 370 种布局。2-2、2-4、3-1 都能完成部署测试。1-7 缺少装置行为 `trap_002_emp`。3-1 的草丛机制仍需和实机核对。关卡表中另有 11 个 ID 缺少源文件。

这里测试的是引擎能否执行动作。未调用大模型、未训练 Skill，结果与仓库中的 80 局实机实验分开。后续选图应排除不允许自主编队的场景，按地图家族与布局分组留出测试集。对 Agent 只提供符合观测条件的信息，未来波次由环境保管。

## 重建完整数据

准备 Git、Python 3.11+ 和 Node.js 22.12+，建议预留 2 GB 空间。首次需要联网。在仓库根目录执行以下命令，macOS 或 Linux 可将 python 换成 python3。

```sh
python offline/prepare.py
node offline/rebuild.mjs
```

第一步将固定版本下载到被 Git 忽略的 `offline/local/`，发现版本不一致或已跟踪文件有改动会停止。第二步在本机建立 AUE 工作区链接、提取数据和执行战斗，重写本地生成文件。无需模拟器、API 密钥或 npm 安装。验证通过时输出 `Verified 402 candidates`。如需重新筛选，请保留仓库里的基准文件用于对照。

| 文件 | 用法 |
|---|---|
| [catalog/catalog.json](catalog/catalog.json) | 全量索引、别名、布局摘要、失败原因。文件字段相对 local/catalog/ |
| [catalog/idle.json](catalog/idle.json)、[catalog/deploy.json](catalog/deploy.json) | 逐关空跑和部署基准，重建时逐项比较 |
| local/catalog/maps/ | 地形，行 0 位于底部 |
| local/catalog/levels/ | 单关 AUE 内容，可能含引擎尚未实现的机制 |
| local/catalog/candidates.json | 已筛选的关卡字典，在 matchContent 的 source 中替换 levels，使用候选 ID 选择关卡 |

## 数据来源

- [ArknightsGameData 国服快照](https://github.com/Kengxxiao/ArknightsGameData/tree/947d8064edd40d0b0174d6cb87525d5153944d84/zh_CN/gamedata)
- [MAA 地形补图](https://github.com/MaaAssistantArknights/MaaAssistantArknights/tree/723f303f55a781c29f78682345e08a1f5fa49fe1/resource/Arknights-Tile-Pos)
- [AUE 引擎](https://github.com/ArknightsDevs/Arknights-Universal-Engine/tree/95da3811552bcdc798942f862c5428fc09d9e567) 及其 [使用说明](https://github.com/ArknightsDevs/Arknights-Universal-Engine/blob/95da3811552bcdc798942f862c5428fc09d9e567/NOTICE.md)

原始数据、引擎源码和编译后的完整战斗内容在本地重建。游戏相关权利归原权利人所有，本目录用于课程研究。
