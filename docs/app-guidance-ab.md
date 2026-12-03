# 手机拥堵提示对照与通道口核验

两段视频都用左侧 A 组表示可收到手机提示，右侧 B 组表示无远程消息。左右使用相同的模拟时钟、机位和光照，人物来自各自模拟的轨迹。要看观众改走另一道**建筑外门**，先看西半场视频；要看内场分流对**全场到站**的影响，再看全场视频。[西半场外门对照 MP4（20 秒）](https://github.com/HenryHoou/kaitak-stadium-routing-review/releases/download/app-guidance-v6/kaitak-west-exterior-ab.mp4) · [全场 Blender 对照 MP4（71 秒）](https://github.com/HenryHoou/kaitak-stadium-routing-review/releases/download/app-guidance-v6/kaitak-app-comparison.mp4)

## 提示是否改变了观众的选择

西半场 JuPedSim 用 4 个建筑出口和 9,899 名观众模拟普通散场。两组的出口都开放，人流自然形成排队。A 每 15 秒根据出口及相邻区域的在场人数比较最近的两个可达出口，预期能省下至少 10 秒才向观众提示。每人最多收到一次，是否采纳按固定种子抽取，采纳概率设为 50%。两组使用相同座位、动身时间、自由步速和行走模型。

| 西半场，第 15 分钟 | A 有手机提示 | B 无远程提示 |
|---|---:|---:|
| 已离开建筑 | 6,107（61.69%） | 5,605（56.62%） |
| 收到提示 / 接受提示 | 4,168 / 2,105 | 0 / 0 |
| 已实际通过建议的另一道外门 | 1,668 | 0 |

全场北舞台试验包含 33,100 名看台观众和 11,900 名内场观众。手机提示只发给尚在内场、确实能走到另一条内场通道的观众。每 10 秒用当前拥挤情况比较两条通往环廊的通道。B 也会就地避让和排队。两组使用相同的静态基础路线、逐人出发时刻、交通目的地与容量约束，辅助移位均关闭。

| 全场，45,000 人 | A 有手机提示 | B 无远程提示 |
|---|---:|---:|
| 第 15 分钟通过内场通道进入环廊 | 3,132 | 2,851 |
| 第 15 分钟在主场馆外 | 14,104 | 14,240 |
| 第 40 分钟在连续园区外 | 17,667 | 17,905 |
| 90% 到指定交通终点 | 1 小时 42 分 56 秒 | 1 小时 57 分 11 秒 |
| 全员到指定交通终点 | 2 小时 10 分 1 秒 | 3 小时 1 分 13 秒 |

全场 A 组有 10,249 人收到提示，5,206 人接受，并且全部实际走过建议通道。将这 5,206 人与 B 组的同一人逐一匹配，确认他们换了通道。A 组末人早到 51 分 12 秒，但第 40 分钟时园区外还少 238 人。差异来自这次固定输入的模拟，实际 App 的阅读、采纳和散场效果仍需实测。[配对核验与两组结果](../evidence/app-guidance-ab.json)

## 体育馆有多少通道口

以组员网页所链接的 `9196766` 五层集成版本为准。南、北舞台的出口分类数量相同，网页中的门区、内部通道和我们模型中的交通终点分别用于不同行程阶段。[组员的项目说明](https://github.com/tranhmor/kaitak-stadium-twin) · [同一提交的门区生成代码](https://github.com/zhuoshi52-bit/kaitak-stadium-twin/blob/9196766a645bdc427cc425e29574660480d1c826/m1_venue/full/gates.py#L3)

| 所问的“口” | 课程模型的数量与含义 |
|---|---|
| 从看台或内场走进环廊 | 五层网页共 45 个通道口分区，含 43 个看台口和 2 个内场口。另设 10 个隧道分区，描述连接通道。 |
| 从建筑向外走 | 网页有 15 个按楼层区分的对外门区，按门名合并为 10 组。门区中引用了 68 条源门线。 |
| 交通接驳 | 全场模型的 7 个终点用于记录到站。 |

将 68 条源门线按原始标识、楼层、标高和投影与全场图逐一核对，全部能匹配。当前有 38 条门线在步行图里存在有支撑的跨门连接，覆盖 15 个门区中的 14 个和全部 10 组门名。

在 v5 全场回放中，观察到行人进入 13 个门区；33,100 名看台观众实际使用了全部 78 个已分配的通道编号和 86 处已分配的环廊交接点。这个交接点清单的划分比网页的看台口分区更细。十秒一帧可以确认门区内有人，精确统计逐扇外门的穿越次数还需要逐步记录跨门事件。现有统计不能判定哪些现场外门开放或闲置。[跨模型及回放覆盖证据](../contributions/zhuoshi/evidence/model-review/passage-coverage.json)

## 复现及播放

全场两组共享 v5 的图和课程数据。按[根目录安装步骤](full-venue-routing.md)准备后运行以下命令。也可将打包的两组回放解压到仓库根目录，在看板中选择 `app-guidance-v6-A` 或 `app-guidance-v6-B`；选中观众后可查看其收到提示、接受建议和通过通道的记录。[下载两组交互回放 ZIP](https://github.com/HenryHoou/kaitak-stadium-routing-review/releases/download/app-guidance-v6/kaitak-app-ab-replays.zip)

~~~powershell
python -m sim_review --minutes 240 --departure prepared --routing static --relocation off --crowd-app on
python -m sim_review --minutes 240 --departure prepared --routing static --relocation off --crowd-app off
~~~

西半场从 `contributions/zhuoshi/` 启动，在安装了该目录 `requirements-jupedsim.txt` 的环境中运行以下命令。实验到第 900 秒结束。

~~~powershell
python -m testbed.mobile_gate_trial --app on --seconds 900 --seed 1 --output west-A.json
python -m testbed.mobile_gate_trial --app off --seconds 900 --seed 1 --output west-B.json
~~~
