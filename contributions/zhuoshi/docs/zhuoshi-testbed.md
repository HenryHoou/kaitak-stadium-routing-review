# Zhuoshi 的散场测试台与验收

这套测试台在 Haoran 的 M2 运行器内增加了 JuPedSim 1.4.2 后端。现场演示与离线实验使用同一套运动、观测和改道代码。当前 M1 提供西半场 9,899 个座位、51 个分区、34 条启用的计数线、17 块显示屏和 4 个出口。完成全场实验还需要 Hongye 交付五层的展平步行面、楼层连接、正式设施 ID 和出生点。

## 本机运行

以下 PowerShell 命令在仓库根目录执行。已有项目环境可直接从第二段开始。新环境需要先安装仓库基础依赖和可选仿真引擎。

~~~powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt -r requirements-jupedsim.txt
~~~

运行同种子西半场配对实验。输出路径应为新目录，程序会保留已有结果。D 门在第 120 个模拟秒关闭。

~~~powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m testbed.offline --seed 1 --approval none --close-gate L2-W-G-D --out ../runs/base-s1
& $py -m testbed.offline --seed 1 --approval auto --p 0.5 --close-gate L2-W-G-D --out ../runs/guided-s1
& $py -m testbed.audit ../runs/base-s1 ../runs/guided-s1
& $py -m testbed.plot_pair ../runs/base-s1 ../runs/guided-s1 --out ../runs/comparison.png
~~~

执行五种子、七组配置的扫描会运行 35 场，写出逐场记录、CSV、汇总 JSON 和图。可用 `--quick` 仅运行种子 1。开发联调可用 `python -m testbed.sample_venue --people 256 --out ../runs/sample-256` 产生固定座位子集，并为单场或批量入口加 `--venue ../runs/sample-256`。抽样目录用于测试台与离线 M2，正式看板使用原始 M1 资产。

~~~powershell
& $py -m testbed.experiment --backend jupedsim --out ../runs/west-sweep
& $py -m testbed.verify --out ../runs/verification.json
$env:PYTHONUTF8 = '1'
& $py -m pytest -q
~~~

现场看板沿用项目 README 的 MongoDB、M2 和前端启动方式。重新构建前端后，在 **Simulation model** 选择 **JuPedSim (individual trajectories)**，在 **Approval** 选择人工审批。M2 创建子进程使用的是启动 M2 的 Python，因此该环境也要安装 JuPedSim。已有客户端省略 `backend` 时继续使用 `meso`。

在 **Stadium** 视图开启 **Live JuPedSim paths**，可直接用右侧 **Approve** 审批。观众实际改道后，绿色短线表示跟随显示屏，橙色表示因关门绕行。点选观众可查看近一分钟的采样轨迹、最近一次改道和当前目标出口；**Locate guided spectator** 可逐个定位正在跟随引导的观众。位置每五个模拟秒更新一次，画面在相邻采样间插值，高度取自 M1 分区表面。**Reroutes only** 用于在拥挤画面中筛出改道者。

## 队友接口

| 接入点 | 约定 |
|---|---|
| Hongye → 测试台 | 沿用 M1 manifest 中的米制坐标、zone、line、gate 和 display ID。展平后的步行面、出口和分区读取 `walkable.geojson`，人口读取 `spawn.json`。新场馆应同时更新共享 `Venue` 读取器支持的图、设施和监控标记。 |
| 测试台 → Haoran | 每 5 个模拟秒提交 `ReadingBatch`，`source=testbed:jupedsim`。区域人数为当前值，正反向过线数为该窗口内累计值。盲区和掉线摄像头省略；零人区域显式上报 0。 |
| Haoran → 测试台 | 读取回复中的 `actuation.displays` 和 `actuation.closed`。观众正向经过显示屏所在计数线时读取生效消息。获批后，消息从下一次被测试台收到时起生效。 |
| 测试台 → Xiaoyang | 逐区真值及个体事件走独立 evaluation 路径。正式预测和决策层只接收传感器与设施状态。M3 使用的人数、面积和监控区集合与 M1 一致。 |

## 运行假设与扩展位置

- `testbed/micro_layout.py` 负责将 M1 几何映射到测试台，并从相邻轨迹点判断有限计数线的穿越方向。区界接缝最多容许 0.3 米；超过时中止并提示检查 M1。观众圆半径为 0.2 米，少量靠墙出生点向本区可用空间内移，以满足引擎碰撞约束。
- `testbed/microscopic.py` 使用 Collision-Free Speed Model 和 0.1 秒运动步长。起步延迟采用中位数 75 秒的对数正态假设；起步前仍计入所属区，座位暂被占用时稍后重试。等待起步的人不参与动力学碰撞。速度、延迟和身体参数需要现场数据校准。
- 路线根据 M1 图选择出口，经实际通道和环廊转向。开放内场相邻摄像分区共用地面，观众直接向下一个通道移动；如将来某个分区边界对应实体门，可在图边标注 `waypoint_required=true`。多层扩展需要 M1 把楼层和楼梯在测试台坐标中展开，避免平面投影重叠。
- 观众自带固定的遵从倾向，参数 `p_follow` 决定群体抽样概率。只有可见指令指向另一个开放出口时才记一次有效曝光。相同的“人、显示屏、目标出口”去重。`guided` 和 `followed` 都按人数去重。接近已关闭的门而改道单独记录。所有出口同时关闭时暂停人员移动，重新开放后恢复。
- 默认摄像头与计数线为理想传感器。单场入口可用 `--camera-noise-sd 0.05 --line-detection 0.97` 测试观测误差；数值是实验假设。监控密度误差受这个设置影响。传感器抽样使用独立随机数流。
- `testbed/runner.py` 负责批次上报、接收指令和汇总指标，两种后端共用。默认观察窗为 3,600 个模拟秒。单场和批量入口都支持用 `--max-duration-s` 指定更长的观察窗，配对比较使用相同设置。未达到 90% 时 T90 为空，批量表保留未完成场次。末次上报对齐 5 秒边界，实际离场时刻精确到运动步长。

## 如何复算

### 全程回放

在 **Spectator paths → Trajectory source → Run archive · individual replay** 选择场次，填入从 1 开始的观众编号，点 **Locate**。时间轴从首个记录点开始，已离场者以实际离场坐标和时刻结束。场次提前停止或观众仍在场时，面板显示末次采样时间。相邻五秒采样间的移动由插值绘制。回放包含仿真的起步事件、显示屏选择和关门绕行；动画没有记录的细微运动无法从采样点推导。

离线运行在各自输出目录生成 `replay.sqlite`。M2 从实时 evaluation 接收初始帧、后续帧及事件并在服务端归档，测试台可位于另一台电脑。默认实时目录为 `testbed/replays`，面板也会发现 `testbed/results-jupedsim` 下的离线归档。可用 `KAITAK_REPLAY_DIR` 和 `KAITAK_EXPERIMENT_DIR` 分别指定两个目录。接口 `GET /api/replays` 列出与场次关联的键，`GET /api/replays/{key}/people/{person}` 仅读取一人的轨迹。保留输入指纹和完整逐批记录的旧场次可用 `python -m testbed.recover_replay <运行目录> --venue <原始M1目录>` 重建。程序对照原记录验证每批人数、计数线、个人事件及终点；全部匹配后才发布为 **Verified reconstruction**。

### 西半场参数扫描与规则复核

~~~powershell
& $py -m testbed.experiment --backend jupedsim --out testbed/results-jupedsim/west-v2 --workers 16 --max-duration-s 10800
& $py -m testbed.scan_review testbed/results-jupedsim/west-v2 --out ../zhuoshi-runs/west-v2-audit.json
& $py -m testbed.review_forecast ../zhuoshi-runs/west-v1-baseline ../zhuoshi-runs/west-v1-guided --sensor-sensitivity --out ../zhuoshi-runs/west-forecast-review.json
~~~

扫描使用原始 M1、5 个配对种子、1 个全开对照、1 个关门对照和 5 个遵从率。单场上限延至 10,800 个模拟秒。通过标准要求同种子两项指标均严格改善。若 T90 已实际发生，且剩余**全部**观众的人数已低于最小步行分区的超阈值人数，后续运动也无法增加超阈值分区·秒，仍能判定这两项指标。完整清场另外统计。M2 对已声明无噪声的虚拟摄像头直接按当前读数除以面积；有噪声和掉线时继续使用估计器。传感器扰动复核固定原来的真实运动和消息，用 5% 计数噪声及 97% 过线检出率重放读数。

`protect_connectors` 是供 Xiaoyang 复核的候选引导规则。它为跨层通道出口处的显示屏保留其仍开放的直达出口，其余显示屏继续分担需求。可用 `testbed.offline --guidance-policy protect_connectors` 在相同种子、关门时刻和遵从率下比较；默认引导规则是 `balanced`。预测复核还比较现有预测、按跨层通道实测过线速率限制出流的候选预测，以及保持当前密度的简单基准，均与 120 秒后的真值对齐。

针对估计器，五个种子的无引导和 `p=0.50` 引导轨迹共十场，统一评估前 3,600 秒。在相同噪声读数上，计入闸口未设离场计数器所产生的过程方差后，最大监控区密度误差从 0.6118 降为 0.3042 人/平方米。另用种子 5、`p=0.50` 做带噪声的完整反馈实验，最大误差为 0.2693。这些数字只衡量虚拟传感器条件下的表现。

针对预测，十场中 T02 通道的两分钟密度平均绝对误差分别为 1.637（现有预测）、0.265（按已观测出流限速）与 0.153（保持当前密度）。后两项是对同一运动记录的回测，尚未用于驱动本轮正式扫描的引导。针对引导，另测的 `protect_connectors` 在同样五个种子、`p=0.50` 的首小时仅疏散 5,060–5,413 人，五个配对基线均已达到 90%。据此已能排除该候选缩短 T90 的可能，额外试验在证据齐备后结束。

### 西半场 9,899 人验收结果

五个种子各运行七组，共 35 场。每场持续至全员离场或三个模拟小时。下表以相同种子的关门无引导组为基线，比较 90% 观众离场时间和超过 2.2 人/平方米的累计分区·秒。负值表示改善。

| 设定遵从率 | 平均 T90 变化（秒） | 平均超阈值变化（分区·秒） | 两项均改善的种子数 |
|---|---:|---:|---:|
| 20% | +175.6 | −735.4 | 2/5 |
| 35% | +272.9 | −599.0 | 1/5 |
| 50% | +222.9 | −705.2 | 0/5 |
| 65% | +102.8 | −896.4 | 3/5 |
| 80% | 未达到 T90 | 最终值未确定 | 0/5 |

在 80% 组，五场到三小时均未达到 90% 离场，而各自的基线都已达到，足以判定引导未缩短 T90。其余四档也各有至少一个种子未同时改善两项指标。本轮五档没有通过所有种子的最低有效遵从率。

35 场共核对 73,504 个回放帧，人数守恒，关门后经该出口离场人数为 0。两场在上限前全员离场，33 场到时仍有人在场，未观测到的清场时间留空。全部理想监控区的最大密度误差为 0.0005 人/平方米。以种子 1 的 50% 组为例，延长观察后，累计拥堵由基线的 2,638 降至 754 分区·秒，T90 由 3,133.5 增至 3,555.4 秒。仅看首小时的 1,850 与 0 会漏掉后段拥堵。

平台 **Evaluation → West half · compliance sweep** 展示配对结果。原始记录、图和 `runs.csv` 在 `evidence/roadmap/west-v2`，逐场复核保存在`evidence/roadmap/west-v2-audit.json`。

### M1 与现场标定的交接

`python -m testbed.accept_venue --venue <目录> --out <结果.json> <同场馆运行目录...>` 检查五层、45,000 个出生点、正式 ID 状态、单出口关闭后的可达性和跨层连接，并复核匹配输入指纹的运行。报告列出每层人数、跨层计数、运行耗时与人数守恒。全场条件未满足时退出码为 1。M1 可以为展平几何提供 `files.testbed_lines` 与 `files.testbed_spawn`，分别沿用现有计数线与出生点格式；跨层分区用 `connects_levels` 标记连接的楼层。展平坐标与 3D 场馆坐标不一致时，交付还需包含每层的坐标映射，现有 3D 叠加仅验证了本次西半场坐标系。

有现场数据时，可在 M1 manifest 的 `files.calibration` 指向 JSON 文件。`source` 记录数据出处和观测场次，`free_speed_m_s` 和 `start_delay_s` 分别保存实测自由步速与起步延迟样本；测试台按种子从样本中抽取。可选的 `clear_width_m` 以 M1 计数线 ID 映射到实测净宽。验收器报告实测值与几何导出值的差异，通道宽度的修订需要同步进 M1 步行面。尚无实测文件时保留原有实验假设。

### 逐场证据

每个正式离线运行目录包含 `config.json`、`observations.jsonl`、`replay.sqlite` 和 `result.json`。每行观测保留上报读数、全区真实人数、监控区密度估计、当批生效指令，以及显示屏曝光、被迫绕行和离场事件。离场事件含时间、出口及位置。结果包含场馆输入哈希、引擎版本、人数、T90、逐区及总超阈值秒数、遵从人数和运行耗时。

`testbed.audit` 独立检查每个批次人数守恒、事件与生效指令的一致性、关门后离场记录，以及从个人离场时刻重建的 T90。T90 取第 `ceil(0.9 × 初始人数)` 名观众的离场时刻。超阈值指标按每个模拟秒、每个步行分区累计，阈值为 2.2 人/平方米。监控区最大密度误差在所有有摄像头区域和每次上报时刻计算。对照时保持种子、出生点和关门设置一致。

`testbed.verify` 基于 NIST TN 1822 的 Verif.2.1、3.1、4.1 检查走廊速度、23 人指定出口、动态关闭出口三种行为。它使用与后端相同的运动模型、时间步长和原生路线切换机制；另由集成测试覆盖 M1 文件、M2 审批和场馆计数。验证范围限于这些组件和场景。[NIST TN 1822，第 3.1 节](https://nvlpubs.nist.gov/nistpubs/technicalnotes/NIST.TN.1822.pdf)

