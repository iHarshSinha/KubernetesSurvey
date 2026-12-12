"""Generate the paper's on-time-success figure from accepted raw runs."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


WINDOW_SECONDS = 5


def load_cohort_shares(folder, deadline):
    run = json.loads((folder / "requests.json").read_text())
    burst = run["phases"]["burst"]
    rows = sorted(
        (row for row in run["requests"] if row["phase"] == "burst"),
        key=lambda row: row["scheduled"],
    )
    width = burst["rps"] * WINDOW_SECONDS
    if len(rows) != burst["rps"] * burst["seconds"] or not rows or len(rows) % width:
        raise ValueError(f"{folder}: incomplete burst cohorts")
    for index, row in enumerate(rows):
        scheduled = burst["start"] + index / burst["rps"]
        if abs(row["scheduled"] - scheduled) > 1e-6:
            raise ValueError(f"{folder}: unexpected arrival schedule")
    hits = [
        row["status"] == 200 and row["finished"] - row["scheduled"] <= deadline
        for row in rows
    ]
    return 100 * np.asarray(hits).reshape(-1, width).mean(axis=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scripted_run", type=Path)
    parser.add_argument("hpa_run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    plt.rcParams.update({
        "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8,
        "legend.fontsize": 7, "pdf.fonttype": 42,
        "axes.spines.top": False, "axes.spines.right": False,
    })
    fig, axes = plt.subplots(2, 1, figsize=(3.45, 3.05), sharex=True, sharey=True)
    for ax, root, title in zip(axes, (args.scripted_run, args.hpa_run), ("Scripted scale-out", "Stock CPU HPA")):
        plan = json.loads((root / "protocol.json").read_text())
        for delay, label, color, style in (
            (0, "Normal readiness", "#005a8d", "-"),
            (20, "20-s readiness gate", "#ad421b", "--"),
        ):
            trials = [
                load_cohort_shares(root / entry["label"], plan["deadline_s"])
                for entry in plan["schedule"] if entry["delay"] == delay
            ]
            if len(trials) != 3:
                raise ValueError(f"{root}: expected three trials at {delay} s")
            midpoints = (np.arange(len(trials[0])) + 0.5) * WINDOW_SECONDS
            ax.fill_between(midpoints, np.min(trials, axis=0), np.max(trials, axis=0),
                            color=color, alpha=0.15, linewidth=0)
            ax.plot(midpoints, np.median(trials, axis=0), color=color, linestyle=style, label=label, lw=1.2)
        ax.axhline(95, color="0.38", linestyle=":", linewidth=0.8)
        if "scale_at_s" in plan:
            ax.axvline(plan["scale_at_s"], color="0.38", linestyle=":", linewidth=0.8)
        ax.set_title(title, loc="left", pad=3)
        ax.set_yticks([0, 50, 100])
        ax.set_ylim(0, 104)
        ax.set_xlim(0, len(midpoints) * WINDOW_SECONDS)
    fig.supylabel("On-time success (%)", x=0.02, fontsize=8)
    axes[-1].set_xlabel("Time since burst onset (s)")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, ncol=2, loc="upper center", bbox_to_anchor=(0.54, 0.99), frameon=False)
    fig.subplots_adjust(left=0.18, right=0.96, top=0.82, bottom=0.15, hspace=0.31)
    fig.savefig(args.output, metadata={"CreationDate": None, "ModDate": None})


if __name__ == "__main__":
    main()
