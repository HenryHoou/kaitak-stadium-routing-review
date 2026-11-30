"""Plot a matched baseline and guided run from saved observations."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def plot_pair(baseline, guided, output):
    data = []
    for directory in (baseline, guided):
        cfg = json.loads((directory / "config.json").read_text(encoding="utf-8"))
        result = json.loads((directory / "result.json").read_text(encoding="utf-8"))
        with (directory / "observations.jsonl").open(encoding="utf-8") as stream:
            series = [(0, 0, 0)] + [(r["t_s"] / 60, 100 * r["exited"] / result["people"], r["true_max_density"])
                                    for r in map(json.loads, stream)]
        data.append((cfg, result, series))
    control, test = data[0][0], data[1][0]
    if control["approval"] != "none" or test["approval"] == "none":
        raise ValueError("Provide an unguided baseline followed by a guided run")
    for field in ("backend", "seed", "close_gate", "close_at_s", "max_duration_s",
                  "camera_noise_sd", "line_detection", "drop_zones", "drop_from_s", "drop_to_s"):
        if control.get(field) != test.get(field):
            raise ValueError(f"Pair differs in {field}")
    if data[0][1]["input_sha256"] != data[1][1]["input_sha256"]:
        raise ValueError("Pair uses different M1 inputs")

    fig, (egress, density) = plt.subplots(1, 2, figsize=(11.5, 4.7), layout="constrained")
    for (cfg, result, series), color in zip(data, ["#52667c", "#0f806a"]):
        minutes, percent, peak = zip(*series)
        label = "No guidance" if cfg["approval"] == "none" else f"Guidance, p = {cfg['p_follow']:.2f}"
        egress.plot(minutes, percent, label=label, color=color, lw=2.2)
        density.plot(minutes, peak, color=color, lw=1.6)
    egress.axhline(90, ls="--", lw=1, color="#666666")
    density.axhline(2.2, ls="--", lw=1, color="#666666")
    egress.set(ylabel="Spectators who have exited (%)", ylim=(0, 101), title="Cumulative departures")
    density.set(ylabel="People per square metre", title="Highest walking-zone density")
    egress.legend(frameon=False, loc="lower right")
    for ax in (egress, density):
        ax.set(xlabel="Simulated time (minutes)", xlim=(0, None), ylim=(0, None))
        if control["close_gate"]:
            ax.axvline(control["close_at_s"] / 60, lw=1, ls=":", color="#825a42")
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", alpha=0.18)
    fig.suptitle(f"{data[0][1]['people']:,} spectators  |  seed {control['seed']}  |  5-second observations", fontsize=14)
    fig.savefig(output, dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("guided", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    plot_pair(args.baseline, args.guided, args.out)

