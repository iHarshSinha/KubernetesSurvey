"""Plot median burst response and the range across valid trials."""

import argparse
import json
import statistics
from pathlib import Path

import matplotlib.pyplot as plt


def plot_summary(summaries, output):
    fig, axes = plt.subplots(2, 1, sharex=True, figsize=(8.5, 6.1), layout="constrained")
    for delay, label, color in ((0, "Normal readiness", "#005a8d"), (20, "+20 s readiness", "#ad421b")):
        group = [item for item in summaries if item["readiness_delay"] == delay and item["basic_checks_pass"]]
        if not group:
            raise ValueError(f"No valid trials for readiness delay {delay}")
        x = [w["burst_window_start_seconds"] + 2.5 for w in group[0]["windows"]]
        for key, scale, ax in (
            ("success_p99_seconds", 1000, axes[0]),
            ("completed_success_rps", 1, axes[1]),
        ):
            windows = [[item["windows"][i][key] for item in group] for i in range(len(x))]
            values = [[v * scale for v in window if v is not None] for window in windows]
            medians = [statistics.median(w) if w else float("nan") for w in values]
            lows = [min(w) if w else float("nan") for w in values]
            highs = [max(w) if w else float("nan") for w in values]
            ax.plot(x, medians, color=color, marker="o", markersize=3, label=f"{label} (n={len(group)})")
            ax.fill_between(x, lows, highs, color=color, alpha=0.16)
    axes[0].axhline(250, color="#555555", linewidth=1, linestyle="--", label="250 ms recovery threshold")
    axes[0].set_ylabel("Successful-request p99 (ms)")
    axes[0].legend(frameon=False)
    axes[1].axhline(65 * 0.95, color="#555555", linewidth=1, linestyle="--", label="95% of offered load")
    axes[1].set_ylabel("Successful completions/s")
    axes[1].set_xlabel("Seconds from burst onset (5-second window centers)")
    axes[1].legend(frameon=False)
    for ax in axes:
        ax.grid(axis="y", alpha=0.25)
        ax.set_xlim(0, max(x) + 2.5)
    fig.suptitle("CPU-based HPA response to a 65 requests/s burst\nMedian and full range across trials")
    fig.savefig(output, dpi=180)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("summary", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    plot_summary(json.loads(args.summary.read_text()), args.output)


if __name__ == "__main__":
    main()
