"""Export the results behind manuscript Tables III to V from the saved runs."""

import csv
import json
from pathlib import Path
from runpy import run_path

DATA = Path("experiments/readiness")
PAIRED = DATA / "paired/runs/02"
HPA = DATA / "hpa-paired/runs/02"


def read_json(path):
    return json.loads(path.read_text())


def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def check_paper_rows(source, label, rows):
    table = source.split(r"\label{" + label + "}", 1)[1].split(r"\end{tabular}", 1)[0]
    cells = [
        [cell.strip() for cell in line.strip()[:-2].split("&")]
        for line in table.split(r"\midrule", 1)[1].splitlines()
        if line.rstrip().endswith(r"\\")
    ]
    if cells != rows:
        raise ValueError(f"Rebuilt rows differ from manuscript {label}")


def pilot_table(root, output, source):
    recover = run_path(str(root / DATA / "reanalysis/reanalyze.py"))["recovery_times"]
    trials = [(path.parent.name, read_json(path)) for path in (root / DATA / "measured").glob("*/requests.json")]
    rows, print_rows = [], []
    for label, run in sorted(trials, key=lambda trial: trial[1]["phases"]["warm"]["start"]):
        warm = [row for row in run["requests"] if row["phase"] == "warm"]
        burst = [row for row in run["requests"] if row["phase"] == "burst"]
        timeouts = sum(row["status"] == "timeout" for row in warm)
        successes = sum(row["status"] == 200 for row in burst)
        original, aligned, deadline = recover(run)
        pair, condition = label.split("-")
        display = f"{int(pair)} {'normal' if condition == 'control' else 'delayed'}"
        rows.append((label, display, len(warm), timeouts, len(burst), successes, original, aligned, deadline))
        print_rows.append([display, str(timeouts), f"{successes:,}",
                           "--" if original is None else str(original),
                           "--" if deadline is None else str(deadline)])
    check_paper_rows(source, "tab:exploratory", print_rows)
    write_csv(output / "table-iii-pilot.csv",
              ("trial", "paper_label", "warm_offered", "warm_timeouts", "burst_offered", "burst_http_200",
               "original_recovery_s", "aligned_recovery_s", "deadline_recovery_s"), rows)


def count_on_time(rows, deadline):
    return len(rows), sum(
        row["status"] == 200 and row["finished"] - row["scheduled"] <= deadline
        for row in rows
    )


def endpoint_bounds(path, run, initial):
    origin = run["phases"]["burst"]["start"]
    wall_origin = run["clock"]["wall"] + origin - run["clock"]["monotonic"]
    last_negative = (None, None, None)
    for line_number, line in enumerate((path / "state.jsonl").read_text().splitlines(), 1):
        snapshot = json.loads(line)
        if "error" in snapshot:
            raise ValueError(f"Query failed in {path.name} at line {line_number}")
        ready = {
            name for item in snapshot["items"]
            if item["kind"] == "EndpointSlice"
            and item["metadata"]["labels"].get("kubernetes.io/service-name") == "work"
            for endpoint in item["endpoints"]
            if endpoint["conditions"].get("ready")
            and (name := endpoint.get("targetRef", {}).get("name"))
            and name not in initial
        }
        before = snapshot["host_before"] - wall_origin
        after = snapshot["host_after"] - wall_origin
        if ready:
            return last_negative, (line_number, before, after), sorted(ready)
        last_negative = (line_number, before, after)
    raise ValueError(f"No new ready endpoint in {path.name}")


def paired_tables(root, output, source, results):
    cells = {}
    counts, timing, timing_print, poll_rows = [], [], [], []
    for mode, group in (("scripted", PAIRED), ("hpa", HPA)):
        folder = root / group
        protocol = read_json(folder / "protocol.json")
        summaries = {t["trial"]: t for t in read_json(results / f"{mode}-summary.json")["trials"]}
        for index, entry in enumerate(protocol["schedule"]):
            label, pair, delay = entry["label"], entry["pair"], entry["delay"]
            path = folder / label
            run = read_json(path / "requests.json")
            summary = summaries[label]
            window = run["phases"]["burst"]
            burst = sorted((r for r in run["requests"] if r["phase"] == "burst"), key=lambda r: r["scheduled"])
            rps = window["rps"]
            if len(burst) != window["seconds"] * rps:
                raise ValueError(f"Incomplete burst for {label}")
            windows = [("full_burst", burst, "burst_on_time" if mode == "scripted" else "full_burst_on_time")]
            if mode == "scripted":
                start = protocol["scale_at_s"]
                end = start + protocol["primary_window_after_target_s"]
                windows.append(("scripted_primary", burst[start * rps:end * rps], "primary_on_time"))
            condition = "normal" if delay == 0 else "delayed"
            for name, cohort, metric in windows:
                n, hits = count_on_time(cohort, protocol["deadline_s"])
                if hits / n != summary[metric]:
                    raise ValueError(f"Counts disagree with the archived {metric} for {label}")
                counts.append((mode, pair, label, condition, name, n, hits, n-hits, f"{100 * (hits / n):.9f}"))
                cells[mode, pair, name, delay] = n, hits

            config = read_json(path / "config.json")
            previous, positive, names = endpoint_bounds(path, run, set(config["initial_pods"]))
            endpoint_time = min(p["endpoint_poll_s"][1] for p in summary["new_pods"])
            if abs(positive[2] - endpoint_time) > 1e-6:
                raise ValueError(f"Endpoint observation disagrees with the summary for {label}")
            poll_rows.append((mode, label, *previous, *positive, " ".join(names)))

            pods = summary["new_pods"]
            ready_time = min(p["ready_s"] for p in pods)
            first_reply = min(p["first_reply_s"] for p in pods)
            if mode == "scripted":
                action = summary["scale_sent_s"]
                desired = run["scale"]["replicas"]
                peak = max(read_json(path / "validation.json")["replica_specs"])
                recovery = None
                recovery_status = "not_reported_for_scripted"
            else:
                action = summary["first_hpa_increase"]["last_scale_s"]
                desired = summary["first_hpa_increase"]["desired"]
                peak = summary["peak_desired_during_burst"]
                recovery = summary["recovery_s"]
                recovery_status = "unobserved_within_burst" if recovery is None else "observed"
            timing.append((mode, label, f"{action:.1f}", desired, peak, f"{ready_time:.1f}", f"{endpoint_time:.1f}",
                           f"{first_reply:.1f}", f"{recovery:.1f}" if recovery is not None else "", recovery_status))
            paper_mode = ("Scripted" if mode == "scripted" else "HPA") if index == 0 else ""
            paper_label = label.replace("00s", "normal").replace("20s", "delay")
            recovery_text = "n/a" if mode == "scripted" else ("--" if recovery is None else f"{recovery:.1f}")
            timing_print.append([paper_mode, paper_label, f"{action:.1f}", f"{desired} / {peak}",
                                 f"{ready_time:.1f}", f"{endpoint_time:.1f}", f"{first_reply:.1f}", recovery_text])

    table_iv, table_iv_print, differences = [], [], []
    for pair in sorted({key[1] for key in cells}):
        percentages = []
        for mode, window in (("scripted", "scripted_primary"), ("scripted", "full_burst"), ("hpa", "full_burst")):
            n1, hits1 = cells[mode, pair, window, 0]
            n2, hits2 = cells[mode, pair, window, 20]
            if n1 != n2:
                raise ValueError(f"Unequal denominators in {mode} pair {pair}")
            percentages.append((f"{100 * (hits1 / n1):.1f}", f"{100 * (hits2 / n2):.1f}"))
            differences.append((mode, pair, window, n1, hits1, hits2, hits1-hits2, f"{100 * (hits1-hits2) / n1:.9f}"))
        table_iv.append((pair, *(x for values in percentages for x in values)))
        table_iv_print.append([str(pair), *(" / ".join(values) for values in percentages)])

    check_paper_rows(source, "tab:paired-trials", table_iv_print)
    check_paper_rows(source, "tab:paired-timeline", timing_print)
    write_csv(output / "table-iv-on-time-success.csv",
              ("pair", "scripted_15_45_normal_pct", "scripted_15_45_delayed_pct",
               "scripted_burst_normal_pct", "scripted_burst_delayed_pct", "hpa_burst_normal_pct",
               "hpa_burst_delayed_pct"), table_iv)
    write_csv(output / "table-v-milestones.csv",
              ("mode", "trial", "first_action_s", "first_desired", "peak_desired", "first_new_ready_s",
               "first_extra_endpoint_poll_end_s", "first_successful_new_pod_reply_s", "recovery_s",
               "recovery_status"), timing)
    write_csv(output / "request-counts.csv",
              ("mode", "pair", "trial", "condition", "window", "offered", "on_time", "missed", "on_time_pct"), counts)
    write_csv(output / "paired-differences.csv",
              ("mode", "pair", "window", "offered_per_trial", "normal_on_time", "delayed_on_time",
               "normal_minus_delayed_on_time", "drop_pp_normal_minus_delayed"), differences)
    write_csv(output / "endpoint-poll-intervals.csv",
              ("mode", "trial", "last_negative_line", "last_negative_start_s", "last_negative_end_s",
               "first_positive_line", "first_positive_start_s", "first_positive_end_s", "new_ready_pods"), poll_rows)


def export_tables(root, results):
    output = results / "tables"
    output.mkdir(parents=True, exist_ok=True)
    source = (root / "manuscript/main.tex").read_text()
    pilot_table(root, output, source)
    paired_tables(root, output, source, results)
    print("Exported Tables III to V, exact request counts, paired differences, and endpoint query intervals.")
