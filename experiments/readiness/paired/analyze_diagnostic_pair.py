"""Rebuild the timing and deadline summaries for an off-node diagnostic pair."""

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median


def read_json(path):
    return json.loads(path.read_text())


def summarize_ms(values):
    values = sorted(1000 * value for value in values)
    if not values:
        return None
    return {"n": len(values), "median_ms": median(values), "p95_ms": values[(95 * len(values) - 1) // 100]}


def duration(rows, start, end):
    return summarize_ms(row[end] - row[start] for row in rows if row[start] is not None and row[end] is not None)


def summarize_cohort(cohort, handlers, initial_pods, deadline):
    on_time = [r for r in cohort if r["status"] == 200 and r["finished"] - r["scheduled"] <= deadline]
    paired_rows = [(r, *handlers[r["request_id"]]) for r in cohort if r["request_id"] in handlers]
    handled = {}
    for group in ("initial", "added"):
        rows = [(r, h) for r, pod, h in paired_rows if (pod in initial_pods) == (group == "initial")]
        handled[group] = {
            "matched": len(rows),
            "deadline_met": sum(r["status"] == 200 and r["finished"] - r["scheduled"] <= deadline for r, _ in rows),
            "accept_to_handler": duration([h for _, h in rows], "accepted", "handler_started"),
            "handler_elapsed": duration([h for _, h in rows], "handler_started", "handler_finished"),
            "handler_thread_cpu": summarize_ms(h["handler_cpu_s"] for _, h in rows),
        }
    return {
        "offered": len(cohort), "on_time": len(on_time),
        "status": dict(Counter(str(r["status"]) for r in cohort)),
        "matched": len(paired_rows),
        "timeouts_with_tcp_connected": sum(r["status"] == "timeout" and r["connected"] is not None for r in cohort),
        "timeouts_with_first_byte": sum(r["status"] == "timeout" and r["first_byte"] is not None for r in cohort),
        "tcp_connect": duration(cohort, "started", "connected"),
        "send_to_first_byte": duration(cohort, "sent", "first_byte"),
        "by_serving_group": handled,
    }


def summarize_samples(samples, wall_onset, windows):
    """Use in-window readings; deltas cover first to last recorded samples."""
    result = {}
    for start, end in windows:
        cohort = [row for row in samples if start <= row["sampled_wall"] - wall_onset < end]
        if len(cohort) < 2:
            continue
        first, last = cohort[0], cohort[-1]
        result[f"{start}_{end}"] = {
            "samples": len(cohort),
            "coverage_s": last["sampled_wall"] - first["sampled_wall"],
            "max_accept_queue": max(row["accept_queue_depth"] for row in cohort),
            "max_active_handlers": max(row["active_handlers"] for row in cohort),
            "cpu_periods": last["nr_periods"] - first["nr_periods"],
            "throttled_periods": last["nr_throttled"] - first["nr_throttled"],
            "listen_overflows": last["listen_overflows"] - first["listen_overflows"],
            "listen_drops": last["listen_drops"] - first["listen_drops"],
        }
    return result


def analyze_trial(path, protocol, expected_gate):
    config = read_json(path / "config.json")
    validation = read_json(path / "validation.json")
    run = read_json(path / "requests.json")
    logs = read_json(path / "work-diagnostics.json")
    if config["readiness_delay_s"] != expected_gate or not all(validation["checks"].values()):
        raise ValueError(f"{path.name}: wrong readiness gate or failed validation.")

    phase = run["phases"]["burst"]
    onset, rate, duration_s = phase["start"], phase["rps"], phase["seconds"]
    if (rate, duration_s) != (protocol["burst_rate_rps"], protocol["burst_duration_s"]):
        raise ValueError(f"{path.name}: burst differs from the protocol.")
    wall_onset = run["clock"]["wall"] + (onset - run["clock"]["monotonic"])
    burst = sorted((row for row in run["requests"] if row["phase"] == "burst"), key=lambda row: row["scheduled"])
    if len(burst) != rate * duration_s or any(abs(row["scheduled"] - (onset + i/rate)) > 1e-6
                                              for i, row in enumerate(burst)):
        raise ValueError(f"{path.name}: missing or mistimed burst arrivals.")
    if any(row["started"] < row["scheduled"] for row in burst):
        raise ValueError(f"{path.name}: early burst dispatch.")
    initial_pods = set(validation["initial_ready_endpoints"])
    if len(initial_pods) != protocol["initial_replicas"] or len(validation["final_ready_endpoints"]) != protocol["target_replicas"]:
        raise ValueError(f"{path.name}: unexpected endpoint counts.")
    handlers, samples = {}, {}
    for pod, lines in logs.items():
        parsed = [json.loads(line) for line in lines.splitlines()]
        samples[pod] = [row for row in parsed if row["event"] == "sample"]
        for row in parsed:
            if row["event"] == "handler" and row["request_id"]:
                handlers[row["request_id"]] = (pod, row)
    first_new_reply = min(row["finished"] - onset for row in burst
                          if row["status"] == 200 and row["pod"] not in initial_pods)
    windows = protocol["planned_windows_s"]
    cohorts = {f"{start}_{end}": summarize_cohort(burst[start*rate:end*rate], handlers, initial_pods,
                                                 protocol["deadline_s"])
               for start, end in windows}
    return {
        "scale_sent_burst_s": run["scale"]["sent"] - onset,
        "scale_ack_burst_s": run["scale"]["received"] - onset,
        "first_new_reply_burst_s": first_new_reply, "dispatch_p99_ms": validation["dispatch_p99_ms"],
        "state_samples": validation["state_samples"], "windows": cohorts,
        "kernel_samples": {
            pod: {"group": "initial" if pod in initial_pods else "added",
                  "windows": summarize_samples(rows, wall_onset, windows)}
            for pod, rows in samples.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    root = parser.parse_args().directory
    protocol = read_json(root / "protocol.json")
    normal, delayed = (analyze_trial(root / f"{gate}s", protocol, gate) for gate in (0, 20))
    differences = {window: 100 * (normal["windows"][window]["on_time"] - delayed["windows"][window]["on_time"])
                   / normal["windows"][window]["offered"] for window in normal["windows"]}
    print(json.dumps({"normal": normal, "delayed": delayed, "normal_minus_delayed_pp": differences},
                     indent=2))


if __name__ == "__main__":
    main()
