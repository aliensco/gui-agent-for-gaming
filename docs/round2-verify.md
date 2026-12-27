# 双轮公开证据离线复核

将统一 ZIP 完整解压，在含 `ark`、`runs`、`verification` 的项目根目录运行。使用已有 Python 3.11 以上环境，依赖版本范围见 `requirements.txt`。命令不会写回原始实验、连接模拟器、读取密钥或调用云模型。

```console
python -B -m ark.round2_verify
```

只有退出码为 0 且 JSON 中 `ok` 为 true 才表示通过。检查范围为两轮实验树。输出包含每轮的局数、公开截图数、隐私省略数、录像段数、冻结策略和结果计数。缺少文件、出现额外证据、摘要不符、排程变化或录像尚未就绪均会失败。收到错误时可按局号定位，并从原始公开包重新解压完整材料。

默认模式逐个读取视频文件计算 SHA-256，按清单检查时间轴和遮挡记录。需要独立检查实际视频帧、时间戳、遮挡像素及 PNG 完整性时运行以下命令，耗时会增加。

```console
python -B -m ark.round2_verify --deep
```

使用项目中已有代码检查另一个解压目录时可以传入 `--root PATH`。打包前可通过 `--manifest FILE` 指定独立清单，键为 ZIP 根目录下使用正斜杠的相对路径，值为小写十六进制 SHA-256。解压后的默认位置为 `verification/sha256.json`。

## 必需材料

|范围|文件|
|---|---|
|项目根目录|清单、`contracts.py`、`ark` 和 `agents` 两个 Python 包|
|两轮根目录 `runs/formal28` 和 `runs/round2c`|`study.json`、`schedule.csv`、`E-next.json`、`F-next.json`、`E-frozen.json`、`F-frozen.json`、`episodes.csv`、`groups.csv`、`report.json`、`report.md` 以及 `runs` 下各 28 个登记目录|
|每局|`ticket.json`、`settings.json`、`events.jsonl`、`recording.json`、`result.json`、`video.json`、`trial.mp4`、清单登记的续片及事件登记的公开 PNG|
|首轮 E1-E1|额外要求 `privacy-omissions.json`，第 034 至 041 张截图在公开包中必须省略。原日志中的截图摘要保留。这局按中断计数|

默认代码入口为 `ark.round2_verify`，复用 `ark.study`、`ark.adb_study` 与 `ark.transfer_report`。角色仲裁依赖 `agents.coordinator`、`agents.roles`、`agents.deepseek_client`、`agents.budget`、Pydantic 2、PyYAML 和 Pillow。逐帧复核另用 `ark.share_video`、NumPy 和带视频解码支持的 OpenCV。

程序按计划顺序从日志重建单局结果、调用用量、部署回执和两代训练排名，复算冻结胜者并核对六局留出测试的局票，检查两轮的录像和日志是否重复。清单用于检测文件变化。私有原片不随包分发，程序只能核对原片摘要在登记、结果与分享清单中是否一致。若需确认包的来源，应另行对照发布者提供的 ZIP 摘要。

## 选做的演习画面覆盖实验

以下命令只读已登记的完整截图，不解码视频。输出目录必须尚不存在且位于原始材料目录之外。

```console
python -B -m ark.practice_fusion runs/formal28 ../practice-r1
python -B -m ark.round2_fusion runs/round2c ../practice-r2 --frozen ../practice-r1/report.json
```

冻结复核使用首轮归档的 `report.json`，其摘要为 `cf49c75fc0ef99cf60e083368c3364195c1ba7b5d6a96684a7bf40f8b8ad3d6f`。同一版本的代码、OpenCV 4.12.0 和 NumPy 2.2.6 可重新生成这份报告。需保留 `ark.practice_fusion`、`ark.round2_fusion`、`ark.transfer_vision`、`ark.real_digits`、`vision.images` 和先导截图 `runs/ark-17-pilot/027-decision.png`。

第二轮按登记将 1-7、1-8、2-1 分别映射到 2-2、3-1、2-4，保留加速和重试帧但不给这两类帧赋予正例标签。这里比较日志代理正例的场景覆盖。三帧方法使用后续画面，不可据此推断实机部署成功率、通关率或真实误报率。
