# Kai Tak Stadium · Zhuoshi's handoff

The full-venue simulator now lives in the repository root under `sim_review/`. The original course entry point still works. [MP4 video, interactive replay and root-level instructions](../../docs/full-venue-routing.md)

[中文交接与演示步骤](HANDOFF.zh-CN.md)

This standalone course package contains the roadmap testbed for the west half and the later full-precinct simulation. Run the commands below from the directory containing this README. In the team repository that directory is `contributions/zhuoshi`. Both versions share the local dashboard. The parent repository keeps its own application and dependencies.

| Version | Use it for | Evidence |
|---|---|---|
| Roadmap v7.5 testbed | Simulate 9,899 spectators in 51 west-half zones. M2 receives counts every five seconds. M3 forecasts density two minutes ahead. M4 proposes guidance and M5 supports manual approval. Choose JuPedSim for individual movement or the zone backend for the original prototype. | [JuPedSim experiments](evidence/roadmap/west-v2/summary.json) · [35-run table](evidence/roadmap/west-v2/runs.csv) · [NIST checks](evidence/roadmap/west-v2-nist.json) |
| Full precinct | Follow 45,000 spectators from a north-stage concert to seven transport destinations. Extract the v4 replay here alongside the course data, select `egress-review-v4-prepared`, and click the 15- or 40-minute timestamp to see how many spectators were outside the stadium or the contiguous park. | [Download the v4 replay](https://github.com/HenryHoou/kaitak-stadium-routing-review/releases/download/egress-review-v4/egress-review-v4-prepared-replay.zip) · [three departure schedules and boundary counts](evidence/model-review/egress-boundary-comparison.json) · [v3 speed comparison](evidence/model-review/speed-comparison.json) |

The team's original M1–M5 prototype is available at [commit f748130](https://github.com/tranhmor/kaitak-stadium-twin/tree/f748130edeadb4ae034f9071d70ae5eff3529546). The course roadmap also calls for a full-stadium JuPedSim guidance experiment. The 45,000-person CPU recording uses a floor-field model and demonstrates outdoor dispersal. Full-venue approval-driven rerouting and a whole-venue compliance sweep remain open.

## Install and open the dashboard

Tested with Python 3.13.9 and Node 24.14. The roadway and building inputs, third-party seat geometry and the 60-minute recording are supplied separately in the team data asset [**course-data.zip**](https://github.com/zhuoshi52-bit/kaitak-stadium-twin/releases/download/zhuoshi-course-v1/course-data.zip). Extract its contents here before building the dashboard. Its three top-level paths are `data/`, `recordings/` and `m5_dashboard/`. File sizes and SHA-256 hashes are in the data manifest. The west-half live testbed uses the M1 assets already in the repository.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-full.txt -r requirements-jupedsim.txt
npm.cmd --prefix m5_dashboard ci
npm.cmd --prefix m5_dashboard run build
docker compose up -d
$env:KAITAK_MONGO_DB = 'kaitak_zhuoshi_handoff'
$env:KAITAK_API_URL = 'http://127.0.0.1:8036'
.\.venv\Scripts\python -m uvicorn m2_service.app:app --host 127.0.0.1 --port 8036
~~~

MongoDB listens on 27027. If the team MongoDB is already running there, reuse it and skip the compose command. The handoff uses a separate database name. For the live west-half scenario open the [dashboard](http://127.0.0.1:8036/), select JuPedSim, start egress and approve the proposed guidance. For the recorded north-stage run, open the [60-minute 3D replay](http://127.0.0.1:8036/?layout=north_end&view=building&scope=precinct&replay=course-north-60min&at=1800&play=1).

## Repeat the experiments

The west-half run uses the same M2 logic offline and needs no database service. The second command runs the paired compliance sweep. Use a fresh output directory for each experiment.

~~~powershell
.\.venv\Scripts\python -m testbed.verify --out nist-checks.json
.\.venv\Scripts\python -m testbed.experiment --backend jupedsim --out runs/west-sweep
~~~

For the north-stage CPU experiment, build the graph once after extracting the data. It creates floor, door and ramp connections and computes the directed cost fields. Each run records all 45,000 spectators. Results go to `runs/sim-review/` and new replays to `runs/assembly-arrivals/`. The supplied handoff recording stays in `recordings/course-north-60min/`.

~~~powershell
.\.venv\Scripts\python -m sim_review.final_build all
.\.venv\Scripts\python -m sim_review.destinations
.\.venv\Scripts\python -m sim_review.audit_vertical_links
.\.venv\Scripts\python -m sim_review --minutes 60
~~~

Use `--relocation off` to keep the same release waves and destination allocation while disabling assisted moves. The current graph uses registered destination floors, supported planar crossings and source-matched facility landings. Registered inputs and graph files are checked at startup. Spectators with an unreachable assignment stay in the population and appear separately in the replay census. The following dated runs used earlier versions of the graph. [Current geometry and paired-run results](HANDOFF.zh-CN.md)

## Interpreting the results

- **West half.** Across five seeds, none of the tested JuPedSim compliance rates from 0.20 to 0.80 improved both T90 and time above 2.2 people/m² for every seed. The original zone backend has separate results. [JuPedSim handoff](docs/zhuoshi-testbed.md) · [Original prototype and results](docs/roadmap-prototype.md)
- **Full precinct.** At 60 minutes, 20,100 spectators had reached a transport destination, 24,900 were still active, and all 45,000 had started. Five active people had stayed at the same position for the last five minutes. The maximum occupancy was two active spectators per 0.6 m cell and height band. The run took 197.62 seconds with the graph already built. The 90% arrival time and clearance time were not observed.
- **Assisted movement.** Stand spectators use their prepared local walking distance and release into available concourse space. Pitch and downstream walkers use individual motion. After a two-minute wait, an agent may be repositioned along connected walking surfaces onto a spot with an available onward step. There were 89,790 such events affecting 25,241 people. Of the arrivals, 4,087 had received assistance. The saved event table identifies each move. Door coverage is incomplete, with 206 source strokes lacking a supported crossing. Some station approach elevations and receiving areas are inferred. Treat this as an assisted, uncalibrated scenario.
- **Comparison window.** The one-hour run starts from the same demand and seeds as the earlier 30-minute experiment. It is a fresh run. Its 30-minute count is 8,090, compared with 8,040 in the earlier replay. Use samples within a single recording for time comparisons.
- **Assets and provenance.** Original and inferred geometry, model assumptions and source inventory are supplied with the dashboard assets. Download the matching [Blender source](https://github.com/zhuoshi52-bit/kaitak-stadium-twin/releases/download/zhuoshi-course-v1/Kai_Tak_Peak_Routes.blend) and full-venue data from the [versioned release](https://github.com/zhuoshi52-bit/kaitak-stadium-twin/releases/tag/zhuoshi-course-v1). The Git branch contains application code, the west-half prototype assets and compact experiment evidence.

## Verification

Run `python -m pytest -q tests` in this directory. The delivery was checked with 31 passing tests, a clean dashboard build, a fresh build of the graph from the included model inputs and a three-minute, 45,000-person run from that graph. The delivered one-hour recording was produced in the working project and its final population was independently counted from the stored frame.

The routing follow-up adds a reproducible floor-grid audit (`python -m sim_review.audit_floor_grid`) and reports the exact individual arrival times at 90% and 100% of the initial population. Run `python -m sim_review --minutes 600` for the longer comparison. It stops early if everyone reaches their assigned transport destination. See the [updated handoff](HANDOFF.zh-CN.md#复查全场寻路) for the comparison and archived replay.
