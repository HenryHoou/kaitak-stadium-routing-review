# 全场动态寻路与 3D 回放

本版将 PR #1 的全场模拟器整合到仓库根目录的 `sim_review/`。北端舞台演唱会场景使用课程数据中的 45,000 个座位分配、逐人出发时刻和七个模型交通终点。视频和交互回放来自同一场关闭辅助移位的运行。[下载 MP4 视频](https://github.com/HenryHoou/kaitak-stadium-routing-review/releases/download/routing-review-v5/kaitak-routing-review-v5.mp4) · [下载交互回放 ZIP](https://github.com/HenryHoou/kaitak-stadium-routing-review/releases/download/routing-review-v5/routing-review-v5-prepared-replay.zip)

## 怎样读视频

右侧给出模拟时钟和三种人数，分别为当前位于主场馆外、当前位于包含主场馆的连续园区地块外，以及已到指定交通终点。分母始终是 45,000 人。场馆和园区均按课程地图的平面边界计数，观众返回时，当前在外人数会相应减少。每十个模拟秒记录一帧。

| 同一批 45,000 名观众 | v4 回放 | 本次动态寻路回放 |
|---|---:|---:|
| 15 分钟时在主场馆外 | 11,083（24.63%） | 25,402（56.45%） |
| 40 分钟时在连续园区外 | 9,049（20.11%） | 35,657（79.24%） |
| 40 分钟已到指定交通终点 | 9,532 | 21,087 |
| 全员到达指定交通终点 | 3 小时 37 分 5 秒 | 1 小时 36 分 18 秒 |

本次逐人核验了 579 帧，45,000 人最终均在各自的接收格内，辅助移位为零。MP4 将全程压缩为约 55 秒，在 15 分钟和 40 分钟处停留供读数。表中采用本次生成的视频对应运行。40 分钟时，已有 36,160 人被观察到至少一次越过连续园区边界，其中 503 人当时已回到边界内。[运行记录与文件校验值](../evidence/full-venue-routing-v5.json)

PR 修正了可步行面内缩距离的单位换算，调整了部分跨面行走耗时和跨层连接，并加入按拥挤程度重算路线的选项。动态模式每隔 15 个模拟秒按当前人群分布更新路线选择，每段实际移动仍按登记的通行时间和步速结算。这次试验同时更新了地图与路线选择，两者各自贡献多少还有待单独对照。课程模型的开放条件和计数线仍需现场核对。[v4 散场口径与对照](../contributions/zhuoshi/HANDOFF.zh-CN.md)

## 从仓库根目录复现

将课程数据解压到仓库根目录，应能看到 `data/demand/prepared.sqlite` 和 `m5_dashboard/public/assembly/`。已有完整数据包放在原课程目录时，根目录入口也能读取它。[下载课程模型数据](https://github.com/zhuoshi52-bit/kaitak-stadium-twin/releases/download/zhuoshi-course-v1/course-data.zip)

~~~powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-full.txt
.\.venv\Scripts\python -m sim_review.final_build all
.\.venv\Scripts\python -m sim_review --minutes 120 --departure prepared --relocation off --routing dynamic
.\.venv\Scripts\python -m sim_review.event_benchmark runs/assembly-arrivals/north-without-relocation-prepared-dynamic-7200s --write-panel
~~~

首次使用 v5 请重建步行图。全员到达指定终点时会提前结束。由根目录启动时，图和结果写入 `runs/`。可用 `--routing static` 在同一版图上做静态对照。两种模式分别保存回放。

## 在看板中播放

下载成品回放可跳过模拟计算。将回放 ZIP 解压到仓库根目录，确认出现 `recordings/routing-review-v5-prepared/arrival-replay.sqlite`。已安装 Python 依赖后，在根目录执行以下命令启动课程看板。

~~~powershell
npm --prefix contributions/zhuoshi/m5_dashboard ci
npm --prefix contributions/zhuoshi/m5_dashboard run build
docker compose up -d
$env:KAITAK_MONGO_DB = 'kaitak_zhuoshi_handoff'
$env:KAITAK_API_URL = 'http://127.0.0.1:8036'
.\.venv\Scripts\python -m uvicorn m2_service.app:app --app-dir contributions/zhuoshi --host 127.0.0.1 --port 8036
~~~

打开回放后可拖动时间轴，或点击 15:00 和 40:00 检查当时的边界读数。直接重跑时，在选择器中选 `north-without-relocation-prepared-dynamic-7200s`。[打开本机成品回放](http://127.0.0.1:8036/?layout=north_end&view=building&scope=precinct&replay=routing-review-v5-prepared)
