# B 岗视觉感知与联合验收

**使用范围**　固定阵容、同一内容区、同一张地图。使用 OpenCV 从文件读取像素，不访问游戏内存、鼠标、网络或 API。当前示例由程序绘制，图形和名字均为测试标记。实机精度待 C 提供脱敏原帧后单独验证。示例和合成结果不得计入正式实验。

## 1　从零复现

Windows 10/11，建议 64 位 CPython 3.12 或 3.13。在仓库根目录双击 `verify-b.cmd`。首次安装依赖需要联网，安装到仓库的 `.venv`。已有环境直接运行下列命令，输出路径请使用新目录。

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py -m unittest discover -s tests -p "test_b*.py" -v
& $py -m vision demo --out runs/b01
```

macOS/Linux 使用 `python3 -m venv .venv` 与 `.venv/bin/python`。一次安装后可断网运行。原项目的 `main.py --group G2` 有独立的演示相机，不能用它验收此模块。回归用随机种子 20261226，耗时随机器变化。若遇到已存在的输出目录，换一个局号，保留旧证据。

| 给谁 | 从 runs/b01/ 取什么 | 用途 |
|---|---|---|
| A | evidence/before/state.json、frame.json、details.json | 状态、帧号、匹配分、可部署格、拒识原因。图像路径相对本次样本根目录 |
| C | evidence/mapping.json、grid-battle.png、grid-drag.png、grid-direction.png | 格心与标定版本。青色为地面，金色为高台，十字为预测点，白圈为该图留出标注 |
| C | evidence/reorder.png、before/、after/、feedback.json | 同一头像的中心变化及朝向证据。feedback.json 仅为合成示范 |
| D | evidence/ranges.png、ranges.json | 上、右、下、左的攻域示例。金框表示中心格，青色表示覆盖格，已裁去图外格 |
| E | evidence/costs.csv、centers.csv、reorder.json、summary.json、errors.json | 逐项复核和错例。unknown 在 CSV 预测列为空，按错误计。JSON 数值未知写 null |
| B | profile.json、cal/、labels.json、holdout/ | 标定、样本、独立留出标签，参照相同结构接入真实画面 |

## 2　让 C 采集什么

向 C 索取以下原尺寸 PNG，保留连续动作前后的帧号、关卡、模拟器型号、窗口内容区大小、DPI、时间、阵容与倍速。遮掉账号等隐私，保证战斗区域中的关键图标和数字完整可见。**只给 B 裁好的内容区**，不含边栏和桌面偏移。

- 标定组包括开局未部署画面、不同费用与卡片亮暗状态、拖动、选朝向、已部署的目标格和方向、胜利与失败结算。为 0–9 收齐单个清晰数字。检查暂停和恢复后的视角是否变化，暂停界面不能混入普通战斗模板。
- 留出组至少 20 张不同战斗帧，包括同一次部署前后各一帧。独立标定至少 10 个未用于拟合的格心，含高台与地面，建议覆盖三种视角。C 在允许的测试环境核实实际落点和朝向，保存前后截图或录像索引。
- 优先按局拆分标定与留出。不得用留出图制作任何模板、调整阈值或反复修订答案。程序拦截同文件、重命名、同像素图和复用控制点，无法识别所有近重复和人为漏报。新地图重新标定，不写固定行动攻略。

## 3　建立实机标定

用 `runs/b01/profile.json` 和 `labels.json` 作**结构示例**，在 `data/stage01/` 单独建实机文件。两者的 `source` 填 `capture`，**不可通过改名或改来源沿用样例数据**。所有路径均为相对于各 JSON 所在目录的路径。图片分到 `cal/` 和 `holdout/`。实机文件留在本地。

```powershell
& $py -m vision.annotate data/stage01/cal/battle.png
```

在窗口里单击记录原图像素点，拖框得到 `[x,y,w,h]`。Ctrl+Z 撤销、Ctrl+C 复制、Ctrl+S 保存新 JSON。框包含两端像素。按下表把点或矩形填写到配置相应位置。此工具依赖 Python 的 Tk 组件，命令行识别和测试不使用 Tk。

| profile.json 字段 | 填写办法 |
|---|---|
| size、grid、revision | 内容区宽高、列行数、人工版本名。更换地图、视角参数或模板时递增 revision。尺寸、控制点、部署格或版本变化会自动改变 calib_id |
| references | 列出所有手工参考原帧，包含取控制点和阈值调试时使用的原帧。模板引用图也会自动计入 |
| tiles.ground、tiles.high | 手工标注的可部署格清单。地图左上角 [0,0]，列向右、行向下。未列入格只能用于绘制范围，不会返回落点 |
| views | battle、drag、direction 分别测 ground 和 high。每组至少四个分散且构成非退化四边形的**交点**，推荐六个以上。每行 [u,v,px,py]，前两个是网格交点坐标，后两个是内容区原图像素。格心按 [列+0.5,行+0.5] 投影。点分布退化、镜像、投影奇点或控制点残差过大时重新取点 |
| anchors | battle、drag、direction、win、loss 五类，每类填 {image,rect}。选固定位置可区分类别的 UI 局部，避免纯色背景、头像和跳动数字。若多类锚点相似，换辨识度高的区域 |
| landmarks | 三个视角各给一组固定地形模板 [{image,rect},…]，如不受动画干扰的清晰路面拐角，检查镜头漂移。失败时不沿用旧标定 |
| roi | cost 费用、life 耐久、kills 已击杀数、bar 全部干员栏。数字框选深底浅字，只含完整数字，保留边距，排除图标、斜杠和总敌人数 |
| digits | 字符串键 0–9，值为一个或多个单字 {image,rect} 样本。若头像费用和状态栏字体不同，每类收两种字体。实机不得使用合成字体替代 |
| operators | 干员名映射到配置。icon 为带纹理的头像裁剪，layer 为 ground 或 high。center 是**相对头像左上角**的卡中心偏移，cost_rect 是相对同一原点的费用框，ready_offset 是可用标记左上角的相对偏移。range 是面朝右时相对自身的攻击格数组 |
| ready | 一张明亮可用状态的局部标记 {image,rect}，选择全阵容共享的稳定区域。卡片费用同时由 OCR 读取，低费、冷却、未知都禁止部署 |
| empty、occupied | empty 指向一张所有候选位均为空的战斗图。occupied 列表按位置采集 {image,tile,direction}，可提供多个样本。方向 up/down/left/right，不可辨填 null。无正例的格子发生明显变化时只能判未知。可用 tile_patch 调整相对格心的 [dx,dy,w,h]，单位为当地格宽 |
| thresholds、ocr | 可选。anchor/landmark/ready/empty/occupied 用 1 减归一化像素均方根差，avatar 用归一化相关。ocr.threshold 默认 0.72，margin 默认 0.035。匹配分不等于概率，只可在标定集上调参 |

举例，头像矩形左上角为 (66,433)，卡片中心为 (117,472)，则 center 填 [51,39]。卡片重排以后用新头像位置加这个向量，不能沿用历史槽位。高台和地面分别拟合单应矩阵，覆盖模板向下旋转一步时把 (dx,dy) 替换为 (−dy,dx)。

## 4　对接实机与复核

```powershell
& $py -m vision inspect --profile data/stage01/profile.json --image data/stage01/holdout/01.png --view battle --out runs/frame01
& $py -m vision range --profile data/stage01/profile.json --image data/stage01/holdout/01.png --operator "填入阵容名" --tile 2 2 --out runs/range01
& $py -m vision review --profile data/stage01/profile.json --labels data/stage01/labels.json --out runs/review01
```

第一条生成 state 和诊断。第二条按实际干员及一个合法展示格替换示例，生成方向图。第三条按标注复核，不达标时返回非零退出码并保留误差表。图像损坏或输入清单有问题时先修复输入。

**labels.json** 中 frames 每项给 image、view、cost，另可给 life 和 kills，未知真值不强填。费用评测仅选能独立取得费用真值的战斗帧。centers 每项给 image、view、tile、pixel，pixel 为 C 或独立标注者确认的格心。reorder 写 before、after 两个已列入 frames 的图名，name 为第二名干员，removed 为已部署干员，before_center、after_center 和 tolerance_px 由独立标注确定。重排前后须能区分，不要把预测值复制回标签。

- 费用按完整数字精确匹配。未知计错，基线至少 20 张且正确率 ≥ 90%。生命和击杀按有真值的子集单列。
- 格心按整数预测和人工落点的欧氏距离除以左右两边中点的投影间距。严格小于 0.25 才合格。至少 10 个且通过率 ≥ 90%，需同时覆盖高台、地面。视角识别另列，错视角禁止执行。
- 重排核验第一名消失、第二名两帧各唯一且中心移动、前后误差均在容差内。再由 C 复查落点与朝向，E 从两张 CSV 复算，保留拒识帧。P50/P95 包含加载、解码、识别时间，不含截图采集、模型或鼠标。

## 5　接入 A 与 C

```python
from vision.perception import BattleVision

vision = BattleVision("data/stage01/profile.json")  # 每个采集流独立实例
fields, detail, board = vision.observe(folder, frame)
state = log.emit("state", frame_id=frame["frame_id"], **fields)
if board is not None:
    coordinator.board = board  # 每帧刷新，不能继续使用 config.yaml 中的合成格位
    proposal = coordinator.decide(frame, state, policy, skills)
```

`analyze(folder, frame)` 保持仓库接口，仅返回业务字段。使用 `observe` 时无需重复调用 analyze。detail 是单独的诊断记录，不能作为新字段混入 v1 严格事件。board 为 None 时不发起新决策，结算时结束，未知时重新观察。原始帧 C 应带正确 view，unknown 可用于离线判别，但不会生成可发给决策器的 board。

C 在拖动与选方向时分别采新帧，重做识别，再用 `vision.grid_center(state["calib_id"], tile)` 查询该视角坐标。坐标属于内容区，窗口偏移、DPI 和鼠标换算仅由 C 做一次。视角或版本失效时捕获 ValueError 并停手。格心只回答几何位置，C 仍需核查焦点、时间、动作编号、占用与费用，验证当前拖动高亮范围。区域模板不能保证识别所有遮挡、敌人、暂停及弹窗。

部署后传完整事件给 `vision.feedback.compare_deploy(action, before, after, after_detail)`。检查同局新帧、原卡消失、新增占格及可见朝向，费用变化只作参考。方向证据不足或冲突时返回 unknown，不允许按旧坐标重试。C 负责最终回执与录像。接口示例见 tests/test_b_handoff.py。

## 6　实验边界

合成样本包含 20 张费用帧，字体大小、平移、亮度及 JPEG 压缩有变化，第 17 张刻意遮住费用。十个格心从渲染投影另取，叠加标准差 1.5 像素的模拟标注扰动。几何、字体和卡片仍来自同一套生成器。结果用于功能回归，不能外推到真实界面、不同皮肤或未标定关卡。模板、部署层、可用标记、范围和控制点都需要人工建立。固定模板不支持任意阵容或未见界面自动泛化。

本模块的代码、合成图及说明使用 AI 辅助生成。交给 E 的报告应注明参与者实际完成的取样、人工标定与复核范围。待实拍验收后另附原始逐帧记录、C 复核结果和自然错例，正式统计中排除合成样本。
