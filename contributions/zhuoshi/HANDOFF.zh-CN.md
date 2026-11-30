# Zhuoshi 的课程交接

这份交付位于 `contributions/zhuoshi/`。课程演示先用西半场 JuPedSim 版展示审批闭环，再用北舞台全场回放展示观众如何从场馆走到交通接驳点。两个版本共用这份交付里的英文面板。

## 取用分支

在现有团队仓库的上一级目录运行下面的命令，会创建独立目录，方便保留自己正在开发的版本。

~~~powershell
git clone --branch zhuoshi/full-venue-handoff --single-branch https://github.com/tranhmor/kaitak-stadium-twin.git zhuoshi-review
cd zhuoshi-review/contributions/zhuoshi
~~~

运行环境、安装命令、MongoDB 配置和看板启动步骤见[运行说明](README.md#install-and-open-the-dashboard)。以下操作在看板启动后执行。

## 演示一 · 按任务书验证观测与引导

西半场包含 51 个分区、9,899 名观众。打开看板，选择 **JuPedSim (individual trajectories)** 和 **Duty manager approves**，保留默认的 D 门关闭事件，点击 **Start egress**。第 120 个模拟秒 D 门关闭。当右侧出现引导提案时点击 **Approve**，打开 **Live JuPedSim paths**，观察遵从指令的观众如何改道，以及后续每五秒上报的计数如何变化。

五个随机种子、七组配置共 35 场。以种子 1、遵从率 50% 为例，引导让累计超阈值时长从 2,638 降至 754 分区·秒，同时 T90 从 3,133.5 延长至 3,555.4 秒。五档遵从率中，没有一档在所有种子上同时改善两项指标。演示审批闭环时可以复现这个取舍。[逐场数据](evidence/roadmap/west-v2/runs.csv) · [JuPedSim 接口与验证](docs/zhuoshi-testbed.md)

如需在 Blender 中检查西半场原始场景，可下载 [Kai_Tak_Peak_Routes.blend](https://github.com/zhuoshi52-bit/kaitak-stadium-twin/releases/download/zhuoshi-course-v1/Kai_Tak_Peak_Routes.blend)。看板直接使用仓库内的 M1 导出文件。

## 演示二 · 查看全场散场到交通节点

下载[全场模型和回放 course-data.zip](https://github.com/zhuoshi52-bit/kaitak-stadium-twin/releases/download/zhuoshi-course-v1/course-data.zip)（392,098,324 字节），将它解压到与本说明同一级的目录，再构建前端。解压后应能看到 `data/demand/prepared.sqlite` 和 `recordings/course-north-60min/arrival-replay.sqlite`。只运行西半场测试台时可跳过这一步。[数据包文件清单与校验值](evidence/course-data-manifest.json)

打开全场回放，可拖动时间轴或选中一名观众查看轨迹。北舞台这场运行包含 45,000 名观众、七个交通终点和 361 个回放帧。第 60 分钟有 20,100 人到达终点，24,900 人仍在行走或排队，其中 5 人连续五分钟停在原位。模拟启用了辅助移位，共涉及 25,241 人。把这些数字用于说明普通散场假设下的运动过程；场馆实测校准和全场审批引导对照实验仍待完成。[一小时结果](evidence/full-venue/north-3600s.json) · [本机回放入口](http://127.0.0.1:8036/?layout=north_end&view=building&scope=precinct&replay=course-north-60min&at=1800&play=1)

## 合并时核对

在 Pull Request 的 **Files changed** 查看本次交付，所有路径都应位于 `contributions/zhuoshi/`。团队可以先从该目录运行两个版本，之后再单独评审需要接入根目录平台的功能。
