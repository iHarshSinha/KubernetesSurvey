"""Verify the new trial archives and build the paper's result tables and figures."""

import argparse
from datetime import datetime
from hashlib import sha256
import csv
import json
from pathlib import Path
import random
from statistics import median

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def read(path):
    return json.loads(path.read_text())


def verify(condition, detail):
    if not condition:
        raise ValueError(detail)


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def arrival_data(trial, seconds, rate, deadline):
    raw = read(trial / "requests.json")
    burst = raw["phases"]["burst"]
    rows = sorted((row for row in raw["requests"] if row["phase"] == "burst"),
                  key=lambda row: row["scheduled"])
    onset = burst["start"]
    verify((burst["seconds"], burst["rps"], len(rows)) == (seconds, rate, seconds * rate), trial)
    verify(all(abs(row["scheduled"] - (onset + i / rate)) < 1e-6 for i, row in enumerate(rows)), trial)
    timely = np.array([row["status"] == 200 and row["finished"] - row["scheduled"] <= deadline
                       for row in rows])
    return raw, rows, timely


def first_hpa_action(trial, raw):
    clock = raw["clock"]
    wall_onset = clock["wall"] + raw["phases"]["burst"]["start"] - clock["monotonic"]
    with (trial / "metrics-state.jsonl").open() as stream:
        for line in stream:
            for item in json.loads(line).get("state", {}).get("items", []):
                if item["kind"] != "HorizontalPodAutoscaler":
                    continue
                status = item["status"]
                stamp = status.get("lastScaleTime")
                if status.get("desiredReplicas", 0) > 2 and stamp:
                    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp() - wall_onset
    return None


def recovery_time(timely, rate):
    counts = timely.reshape(-1, 5 * rate).sum(axis=1)
    return next((5 * (i + 2) for i, (a, b) in enumerate(zip(counts, counts[1:]))
                 if a >= 190 and b >= 190), None)


def bootstrap(groups, plan):
    rng = random.Random(plan["seed"])
    draws = [
        median([value for group in groups for value in rng.choices(group, k=len(group))])
        for _ in range(plan["draws"])
    ]
    return np.percentile(draws, plan["interval_percentiles"])


def effect_row(label, window, values, archive, plan, phases=None):
    groups = [[point for point, tag in zip(values, phases) if tag == group]
              for group in ("early", "late")] if phases is not None else [values]
    ci = bootstrap([group for group in groups if group], plan)
    point = median(values)
    verify(len(values) == archive["pairs"] and abs(point - archive["median_pp"]) < 1e-9
           and np.allclose(ci, archive["percentile_95_ci_pp"], rtol=0, atol=1e-9), label)
    return {"analysis": label, "window": window, "pairs": len(values),
            "median_normal_minus_delayed_pp": point, "ci95_lower_pp": ci[0], "ci95_upper_pp": ci[1]}


def main_pairs(root, plan):
    store = root / "offnode-unattended"
    saved = read(store / "study-summary.json")
    verify(read(store / "status.json")["state"] == "completed", "Main study is incomplete.")
    effects, paired_rows = [], []
    timelines = {}
    deadline = plan["standard_trace"]["deadline_s"]
    rate = 40
    for mode, section in saved.items():
        scheduled = plan[mode]["schedule"]
        verify(len(section["pairs"]) == len(scheduled) == 20, mode)
        verify([pair["pair"] for pair in section["pairs"]] == [row["pair"] for row in scheduled], mode)
        low, high = plan[mode]["primary_window_s"]
        timeline = {0: [], 20: []}
        normal_minus_delayed, action_gaps, action_phases, matched_gaps, matched_phases = [], [], [], [], []
        for pair, entry in zip(section["pairs"], scheduled):
            verify(pair["gate_order_s"] == entry["readiness_order_s"] and pair["accepted_attempt"] == 1, pair["pair"])
            archive = root / pair["archive"]
            base = archive / f"pair-{pair['pair']:02}" if mode == "scripted" else archive
            attempt = base / f"attempt-{pair['accepted_attempt']:02}"
            verify(mode != "hpa" or pair["phase"] == entry["phase"], pair["pair"])
            by_gate = {}
            for gate in (0, 20):
                path = attempt / f"{gate}s"
                cfg = read(path / "config.json")
                checks = read(path / ("validation.json" if mode == "scripted" else "summary.json"))["checks"]
                verify(all(checks.values()) and cfg["readiness_delay_s"] == gate, path)
                raw, rows, timely = arrival_data(path, 75, rate, deadline)
                timeline[gate].append(100 * timely.reshape(-1, 5 * rate).mean(axis=1))
                record = pair["trials"][str(gate)]
                count = int(timely[low * rate:high * rate].sum())
                outcome = record if mode == "scripted" else record["burst"]
                verify(count == outcome["on_time"] and outcome["offered"] == (high - low) * rate, path)
                initial = set(read(path / "validation.json")["initial_ready_endpoints"]) if mode == "scripted" else set(cfg["initial_pods"])
                onset = raw["phases"]["burst"]["start"]
                reply = min((row["finished"] - onset for row in rows if row["status"] == 200
                             and row["pod"] and row["pod"] not in initial), default=None)
                verify(reply == record["first_new_reply_burst_s"], path)
                if mode == "scripted":
                    verify(reply is not None and reply < low, path)
                    by_gate[gate] = {"on_time": count, "first_reply_s": reply}
                else:
                    action = first_hpa_action(path, raw)
                    verify(action == record["first_action_burst_s"], path)
                    recovery = recovery_time(timely, rate)
                    verify(recovery == record["recovery_s"], path)
                    indices = [i for i, row in enumerate(rows) if action is not None
                               and onset + action <= row["scheduled"] < onset + action + 30]
                    aligned = sum(bool(timely[i]) for i in indices)
                    complete = action is not None and 0 <= action <= 45 and len(indices) == 1200
                    verify((record["after_action"]["complete"] if record["after_action"] else False) == complete, path)
                    if record["after_action"] is not None:
                        verify((len(indices), aligned) == (record["after_action"]["offered"],
                                                          record["after_action"]["on_time"]), path)
                    by_gate[gate] = {"on_time": count, "first_reply_s": reply, "scale_action_s": action,
                                     "aligned_offered": len(indices), "aligned_on_time": aligned,
                                     "aligned_complete": complete, "recovery_s": recovery,
                                     "phase_offset_s": record["phase_offset_s"],
                                     "assigned_phase_hit": record["in_assigned_phase"]}
            gap = 100 * (by_gate[0]["on_time"] - by_gate[20]["on_time"]) / ((high - low) * rate)
            verify(abs(gap - pair["normal_minus_delayed_pp"]) < 1e-9, pair["pair"])
            normal_minus_delayed.append(gap)
            row = {"mode": mode, "pair": pair["pair"], "assigned_phase": pair.get("phase"),
                   "primary_offered_per_trial": (high - low) * rate, "normal_minus_delayed_pp": gap}
            keys = ("on_time", "first_reply_s", "scale_action_s", "aligned_offered", "aligned_on_time",
                    "aligned_complete", "recovery_s", "phase_offset_s", "assigned_phase_hit")
            for gate, label in ((0, "normal"), (20, "delayed")):
                row.update({f"{label}_{key}": by_gate[gate].get(key) for key in keys})
            paired_rows.append(row)
            if mode == "hpa":
                if all(arm["aligned_complete"] for arm in by_gate.values()):
                    aligned_gap = (by_gate[0]["aligned_on_time"] - by_gate[20]["aligned_on_time"]) / 12
                    verify(abs(aligned_gap - pair["action_relative_gap_pp"]) < 1e-9, pair["pair"])
                    action_gaps.append(aligned_gap)
                    action_phases.append(pair["phase"])
                phase_match = all(arm["assigned_phase_hit"] for arm in by_gate.values())
                verify(phase_match == pair["both_in_assigned_phase"], pair["pair"])
                if phase_match:
                    matched_gaps.append(gap)
                    matched_phases.append(pair["phase"])
        phases = [pair["phase"] for pair in section["pairs"]] if mode == "hpa" else None
        label = "Scripted primary" if mode == "scripted" else "HPA primary"
        effects.append(effect_row(label, f"Burst {low}–{high} s", normal_minus_delayed,
                                  section["primary"], plan["bootstrap"], phases))
        if mode == "hpa":
            effects.append(effect_row("HPA action-aligned", "First 30 s after the recorded action",
                                      action_gaps, section["action_aligned"], plan["bootstrap"], action_phases))
            effects.append(effect_row("HPA phase-matched sensitivity", "Burst 0–75 s, both gates in assigned phase",
                                      matched_gaps, section["phase_matched"], plan["bootstrap"], matched_phases))
        timelines[mode] = timeline
    return effects, paired_rows, timelines


def sweep(root, plan):
    store = root / "offnode-delay-sweep"
    saved = read(store / "summary.json")
    schedule = plan["delay_sweep"]
    verify(read(store / "status.json")["state"] == "completed", "Sweep is incomplete.")
    verify(saved["completed"] == len(saved["blocks"]) == len(schedule["schedule"]) == 5, "Sweep block count.")
    low, high = schedule["late_window_s"]
    rows = []
    for block, entry in zip(saved["blocks"], schedule["schedule"]):
        verify((block["block"], block["order_s"], block["accepted_attempt"])
               == (entry["block"], entry["readiness_order_s"], 1), block["block"])
        path = root / block["archive"] / f"attempt-{block['accepted_attempt']:02}"
        for gate in entry["readiness_order_s"]:
            trial = path / f"{gate}s"
            verify(read(trial / "config.json")["readiness_delay_s"] == gate
                   and all(read(trial / "validation.json")["checks"].values()), trial)
            _, _, timely = arrival_data(trial, schedule["burst_s"], 40, plan["standard_trace"]["deadline_s"])
            late = timely[low * 40:high * 40]
            count = int(late.sum())
            reply = block["trials"][str(gate)]["first_new_reply_burst_s"]
            verify(len(late) == 1200 and count == block["trials"][str(gate)]["on_time"]
                   and reply is not None and reply < low, trial)
            delta = (count - block["trials"]["0"]["on_time"]) / 12
            verify(abs(delta - block["minus_zero_gate_pp"][str(gate)]) < 1e-9, trial)
            rows.append({"block": block["block"], "readiness_delay_s": gate, "offered": len(late),
                         "on_time": count, "on_time_pct": count / 12,
                         "change_from_zero_pp": delta, "first_new_reply_burst_s": reply})
    by_gate = []
    for gate in sorted(set(row["readiness_delay_s"] for row in rows)):
        selected = [row for row in rows if row["readiness_delay_s"] == gate]
        share = median(row["on_time_pct"] for row in selected)
        delta = median(row["change_from_zero_pp"] for row in selected)
        archived = saved["gates"][str(gate)]
        verify(abs(share - archived["median_on_time_pct"]) < 1e-9
               and abs(delta - archived["median_change_from_zero_pp"]) < 1e-9, gate)
        by_gate.append({"readiness_delay_s": gate, "blocks": len(selected),
                        "median_on_time_pct": share, "median_change_from_zero_pp": delta,
                        "min_change_from_zero_pp": min(row["change_from_zero_pp"] for row in selected),
                        "max_change_from_zero_pp": max(row["change_from_zero_pp"] for row in selected)})
    return rows, by_gate


def quota(root, plan):
    archive = root / "paired/runs/offnode-quota-pair-01"
    protocol = read(archive / "protocol.json")
    saved = read(archive / "summary.json")
    rows = []
    for limit, label in ((350, "control"), (700, "raised")):
        trial = archive / f"{limit}m"
        verify(all(read(trial / "validation.json")["checks"].values()), trial)
        _, _, timely = arrival_data(trial, 75, 40, plan["standard_trace"]["deadline_s"])
        for low, high in protocol["planned_windows_s"]:
            late = timely[low * 40:high * 40]
            count = int(late.sum())
            entry = saved[label]["windows"][f"{low}_{high}"]
            verify((len(late), count) == (entry["offered"], entry["on_time"]), trial)
            rows.append({"starting_pod_quota_after_second_45_mcpu": limit,
                         "burst_start_s": low, "burst_end_s": high,
                         "offered": len(late), "on_time": count,
                         "on_time_pct": 100 * count / len(late)})
    return rows


PLOT_STYLE = {
    "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8,
    "legend.fontsize": 7, "pdf.fonttype": 42,
    "axes.spines.top": False, "axes.spines.right": False,
}
PDF_METADATA = {"CreationDate": None, "ModDate": None}


def timeline_figure(data, output):
    plt.rcParams.update(PLOT_STYLE)
    fig, axes = plt.subplots(2, 1, figsize=(3.44, 3.32), sharex=True, sharey=True)
    for ax, (mode, title) in zip(axes, (("scripted", "(a) Scripted scale-out"), ("hpa", "(b) Stock CPU HPA"))):
        x = (np.arange(15) + .5) * 5
        if mode == "scripted":
            ax.axvspan(45, 75, color="0.93", zorder=0)
            ax.axvline(15, color="0.38", linestyle=":", linewidth=.85)
        ax.axhline(95, color="0.5", linestyle=":", linewidth=.75)
        settings = ((0, "Normal", "#176B9B", "-"), (20, "20-s gate", "#B34B22", "--"))
        for gate, label, color, line in settings:
            q1, center, q3 = np.percentile(data[mode][gate], (25, 50, 75), axis=0)
            ax.fill_between(x, q1, q3, color=color, alpha=.14, linewidth=0)
            ax.plot(x, center, linestyle=line, color=color, linewidth=1.4, label=label)
        ax.set_title(title, loc="left", pad=5)
        ax.set_ylim(0, 104)
        ax.set_xlim(0, 75)
        ax.set_yticks((0, 25, 50, 75, 100))
    axes[-1].set_xticks(np.arange(0, 76, 15))
    axes[-1].set_xlabel("Time since scheduled burst onset (s)")
    fig.supylabel("On-time requests (%)", x=.008)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(.55, .997),
               ncol=2, frameon=False)
    fig.subplots_adjust(left=.174, right=.97, top=.852, bottom=.14, hspace=.39)
    fig.savefig(output, metadata=PDF_METADATA)
    plt.close(fig)


def sweep_figure(rows, summaries, output):
    plt.rcParams.update(PLOT_STYLE)
    fig, ax = plt.subplots(figsize=(3.44, 2.28))
    for block in sorted({row["block"] for row in rows}):
        selected = sorted((row for row in rows if row["block"] == block),
                          key=lambda row: row["readiness_delay_s"])
        ax.plot([r["readiness_delay_s"] for r in selected], [r["on_time_pct"] for r in selected],
                color="#91a3ac", linewidth=.7, marker=".", markersize=3, alpha=.7)
    ax.plot([row["readiness_delay_s"] for row in summaries],
            [row["median_on_time_pct"] for row in summaries], color="#176B9B",
            linewidth=1.45, marker="o", markersize=3.5, label="Median")
    ax.set_xlim(-1.65, 41.65)
    ax.set_ylim(64, 102.8)
    ax.set_yticks([65, 75, 85, 95, 100])
    ax.set_xticks([0, 5, 10, 20, 40])
    ax.set_xlabel("Readiness delay (s)")
    ax.set_ylabel("On-time requests (%)")
    ax.grid(axis="y", linewidth=.5, color=".91", zorder=0)
    ax.legend(loc="lower left", frameon=False)
    fig.subplots_adjust(left=.18, right=.97, top=.96, bottom=.22)
    fig.savefig(output, metadata=PDF_METADATA)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    root = args.workspace / "experiments/readiness"
    for line in (root / "offnode-study-v1.sha256").read_text().splitlines():
        digest, name = line.split("  ", 1)
        verify(sha256((root / name).read_bytes()).hexdigest() == digest, "Frozen protocol or schedule changed.")
    plan = read(root / "offnode-study-v1-schedule.json")
    effects, paired_rows, timeline = main_pairs(root, plan)
    sweep_rows, sweep_summary = sweep(root, plan)
    quota_rows = quota(root, plan)
    args.output.mkdir(parents=True, exist_ok=True)
    for name, rows in (
        ("main-effects.csv", effects), ("paired-counts.csv", paired_rows),
        ("sweep-counts.csv", sweep_rows), ("sweep-summary.csv", sweep_summary),
        ("quota-check.csv", quota_rows),
    ):
        write_csv(args.output / name, rows)
    timeline_figure(timeline, args.output / "recovery-timeline.pdf")
    sweep_figure(sweep_rows, sweep_summary, args.output / "readiness-sweep.pdf")
    print("Verified 40 main-study pairs, 25 sweep trials, and the exploratory quota pair.")


if __name__ == "__main__":
    main()
