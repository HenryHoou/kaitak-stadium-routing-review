# Zhuoshi 的课程交接

这份交付位于 `contributions/zhuoshi/`。课程演示先用西半场 JuPedSim 版展示审批闭环，再用北舞台全场回放展示观众如何从场馆走到交通接驳点。两个版本共用这份交付里的英文面板。

## 取用分支

在现有团队仓库的上一级目录运行下面的命令，会创建独立目录，方便保留自己正在开发的版本。

~~~powershell
git clone --branch main --single-branch https://github.com/HenryHoou/kaitak-stadium-routing-review.git zhuoshi-review
cd zhuoshi-review/contributions/zhuoshi
~~~

运行环境、安装命令、MongoDB 配置和看板启动步骤见[运行说明](README.md#install-and-open-the-dashboard)。以下操作在看板启动后执行。

## 12 月 2 日更新 · 终点、楼面与跨层连接

七个交通终点现分别登记接收格。四个终点使用图集里指定的楼面和接收区或点位。另三个终点原来仅按二维距离选楼面，旧接收格与场景登记高度相差约 4 至 9 米。修订后，这三个终点只接受在原点位邻域内、高度吻合且落在源楼面多边形内的格。重建后七组接收格互不重叠，分别与代价场的零值格完全吻合。按实际座位、出发分配与看台接驳复查，45,000 人各有通向指定终点的有向路线。登记文件里的位置和置信度有不同来源，现场仍需核实。[终点核验](evidence/model-review/transport-registration.json)

普通楼面的格中心和相邻格之间的整条步行线都按原始多边形检查，包括孔洞。783 个普通楼面共有 1,297,628 个格中心，越界数从旧图的 6,749 降至 0。两个区域相邻时，模型会查找登记门口、共用边界或同高度的实际重叠面。运行前会核对构图输入与缓存的校验值，旧图需要重建。[楼面检查](evidence/model-review/floor-grid.json)

跨层检查要求两端落面匹配、方向正确且梯段内部能贯通。190 段楼梯中有 155 段验证了双向通路，62 项扶梯中有 55 项取得完整下行连接证据。看台图册的 2,258 条步级记录中，584 条验证了直接连接。电梯的 71 个梯井组里，43 组在至少两个不同楼层验证到门前的步行路径。课程场景未启用乘梯服务。其余记录的缺口包括落点附近没有合适的格、缺少标高或缺少整段支撑，不能据此判断现场设施能否通行。[跨层逐类说明](evidence/model-review/vertical-connections.zh-CN.md)

解压原始课程数据后，在本目录运行以下命令。前两条构建并检查图，接下来的两次运行共享同一批人的座位、目的地和出发时刻，只改变是否允许辅助移位。

~~~powershell
python -m sim_review.final_build all
python -m sim_review.destinations
python -m sim_review --minutes 200 --relocation on
python -m sim_review --minutes 200 --relocation off
python -m sim_review.audit_progress runs/assembly-arrivals/north-without-relocation-12000s --until 10800
~~~

每分钟记录四个互斥人数：待进入步行模拟、移动或排队、已到指定终点、分配路线在图中不可达。四项之和应为 45,000。不可达人员保留身份和原分配，不占其他人的接驳队首。看台前段仍使用预制步行距离，抵达有空位的接收格后才进入逐步运动。回放的个人时间线标明辅助移位；相应采样区间的两端不连成步行线。整体到站指标使用全部 45,000 人作分母。

要复核长时间低进度，可运行 `python -m sim_review.benchmark_movement`。在无辅助的合成测试中，单人以 0.25 米/秒走完 1.2 米需 4.80 秒；下游在第 2 秒放行后，队尾在第 2.96 秒到达。分钟日志分别统计目标格容量不足、途中格容量不足和缺少后继节点。前两项是被拒的运动尝试次数。连续十秒净位移很小，也可能来自等待、缓行或折返，不能直接换算为排队长度。[合成测试结果](evidence/model-review/movement-benchmarks.json)

在旧图 `368ca25` 上另做了同条件对照。开启辅助时 45,000 人在 189 分 49 秒全部到站，共 160,775 次移位，涉及 27,167 人。关闭辅助时也全部到站，末人晚约 46 秒。前 180 分钟，净速度低于 0.10 米/秒的有效活动人时占比分别为 69.05% 和 70.17%。这些数字只描述这次固定输入。[旧图双组逐帧核验](evidence/model-review/legacy-graph-ablation.json)

西半场审批演示也做了修正：设施状态变更会撤回未审批的旧提案，停止运行后拒收观测，时间倒退的批次会被拒绝。这条审批链独立于全场回放。现场比对还需要有来源的建筑出口和园区边界、各设施开放状态及实测流率。现有结果的完成时刻统一指到达指定交通接驳点。

## 演示一 · 按任务书验证观测与引导

西半场包含 51 个分区、9,899 名观众。打开看板，选择 **JuPedSim (individual trajectories)** 和 **Duty manager approves**，保留默认的 D 门关闭事件，点击 **Start egress**。第 120 个模拟秒 D 门关闭。当右侧出现引导提案时点击 **Approve**，打开 **Live JuPedSim paths**，观察遵从指令的观众如何改道，以及后续每五秒上报的计数如何变化。

五个随机种子、七组配置共 35 场。以种子 1、遵从率 50% 为例，引导让累计超阈值时长从 2,638 降至 754 分区·秒，同时 T90 从 3,133.5 延长至 3,555.4 秒。五档遵从率中，没有一档在所有种子上同时改善两项指标。演示审批闭环时可以复现这个取舍。[逐场数据](evidence/roadmap/west-v2/runs.csv) · [JuPedSim 接口与验证](docs/zhuoshi-testbed.md)

如需在 Blender 中检查西半场原始场景，可下载 [Kai_Tak_Peak_Routes.blend](https://github.com/zhuoshi52-bit/kaitak-stadium-twin/releases/download/zhuoshi-course-v1/Kai_Tak_Peak_Routes.blend)。看板直接使用仓库内的 M1 导出文件。

## 演示二 · 查看全场散场到交通节点

下载[全场模型和回放 course-data.zip](https://github.com/zhuoshi52-bit/kaitak-stadium-twin/releases/download/zhuoshi-course-v1/course-data.zip)（392,098,324 字节），将它解压到与本说明同一级的目录，再构建前端。解压后应能看到 `data/demand/prepared.sqlite` 和 `recordings/course-north-60min/arrival-replay.sqlite`。只运行西半场测试台时可跳过这一步。[数据包文件清单与校验值](evidence/course-data-manifest.json)

打开全场回放，可拖动时间轴或选中一名观众查看轨迹。北舞台这场运行包含 45,000 名观众、七个交通终点和 361 个回放帧。第 60 分钟有 20,100 人到达终点，24,900 人仍在行走或排队，其中 5 人连续五分钟停在原位。模拟启用了辅助移位，共涉及 25,241 人。把这些数字用于说明普通散场假设下的运动过程；场馆实测校准和全场审批引导对照实验仍待完成。[一小时结果](evidence/full-venue/north-3600s.json) · [本机回放入口](http://127.0.0.1:8036/?layout=north_end&view=building&scope=precinct&replay=course-north-60min&at=1800&play=1)

已按发布清单核对数据包中的 134 个文件，并解码全部 361 帧。逐分钟的入场前、行走中和已到站人数与结果报告一致，最后五分钟每帧位置都未改变的 5 名活跃观众也与末态快照一致。回放元数据记录的 5 个源文件中有 4 个与交接提交 `0fefac1` 的内容校验值有差异，比较后续改动的效果时，应先用同一组输入重新运行该提交作为基线。

## 复查全场寻路

下文记录 12 月 1 日的旧图实验，可从 [v1 Release 下载该场全员到站 3D 回放](https://github.com/HenryHoou/kaitak-stadium-routing-review/releases/download/full-venue-v1/full-venue-replay.zip)。将 ZIP 解压到本说明所在目录，按上文准备场景并启动看板，选择 `review-north-full`。要复现实验数值，请先检出提交 `368ca25`。

在本目录激活项目虚拟环境并解压发布数据，然后运行以下三条命令。

~~~powershell
python -m sim_review.final_build all
python -m sim_review.audit_floor_grid
python -m sim_review --minutes 600
~~~

楼面检查会把网格中心从米换算到模型单位，逐个检查它是否落在所属普通楼面的源多边形内。此次重建的 783 个普通楼面共有 1,304,370 个网格中心，其中 6,749 个在源轮廓外，最大偏离 0.531 米。此次寻路对照使用同一份图，因此这个误差在两组中都存在。

相邻格的移动在同一步结算，行人可以接替这一步腾出的位置。跨面步行受阻后，行人重新比较能通过的支路。如果行人已踏上长连接、仍在原格内，只有存在反向步行边、这一步也有足够时间原路折返，才允许退回起点改道。折返计入行走距离和时间。跨越多个网格的单向连接在起步前检查中间格。并行避碰从同一时刻的坐标计算位移，重合的两人向相反方向分开。

在合成的单向分叉上，原版行人在 20 秒内连续 40 次受阻。修订版以 1.25 米/秒起步时沿已有支路在 1.92 秒到达。双向连接上，以 0.4 米/秒先走半步的行人可以原路折返，全程 7 秒。

新运行每分钟记录三组互斥人数。`not_yet_admitted` 统计尚未进入显式步行模拟的人，`walking` 统计已进入模拟、仍在移动或等待的人，`arrived` 统计已到达指定交通终点的人。`active_still_5min` 是活跃人群中连续 300 秒坐标未变的人数，辅助移位也算位置变化。`reached_concourse` 单独记录已完成本地出口交接的人数。T90 和 T100 分别是累计到达人数达到总人数 90% 和 100% 的模拟时刻。观察窗口内未达到的指标保存为 `null`。

上述命令设置 600 分钟观察上限，全员到达指定交通终点时提前结束。启动看板后，可以打开[本机重跑结果](http://127.0.0.1:8036/?layout=north_end&view=building&scope=precinct&replay=north-connected-recovery-36000s&at=3600)。结果目录中的 `north-36000s.json` 给出停止原因、到达指标及逐分钟人数，`relocations.npz` 记录辅助移位。也可以直接将交付的回放 ZIP 解压到本目录，打开[归档回放](http://127.0.0.1:8036/?layout=north_end&view=building&scope=precinct&replay=review-north-full&at=3600)。

## 12 月 1 日同机运行结果

两组使用同一张重建图、45,000 人的座位、出发时刻和目标分配，均启用原有的辅助移位。人数与时间分别取自每组自己的完整运行。

| 版本 | 60 分钟到达 | 180 分钟到达 | 90% 到达 | 全员到达 | 曾接受辅助移位 |
|---|---:|---:|---:|---:|---:|
| PR 原版 0fefac1 | 20,099 | 43,565 | 158 分 36 秒 | 191 分 25 秒 | 26,891 |
| 修订版 | 20,195 | 43,748 | 156 分 56 秒 | 189 分 49 秒 | 27,167 |

修订版的峰值为每个物理格和高度带 2 人。原版在延长观察窗口后同样全员到达。合成回归验证了受阻后能合法改道；同一批人上的完成时间差异还需要跨种子验证。每个版本统计的终点都是分配的交通接驳点，整场模拟含临时几何与辅助移位，现场清场时间仍需实测校准。

末态还有一项记录缺口。45,000 人都有交通终点到达时刻，其中 777 人缺少本地出口交接时刻，且这 777 人都曾接受辅助移位。因此本次可报告全员到站时刻，本地出口的时刻记录仅覆盖 44,223 人。

本轮共通过 44 项测试，含 JuPedSim 和 MongoDB 集成测试。西半场 9,899 人另跑了 240 模拟秒，48 批观测均满足人数守恒，审批后的引导覆盖 1,849 人，953 人遵从。

## 合并时核对

在 Pull Request 的 **Files changed** 查看本次交付，所有路径都应位于 `contributions/zhuoshi/`。团队可以先从该目录运行两个版本，之后再单独评审需要接入根目录平台的功能。
