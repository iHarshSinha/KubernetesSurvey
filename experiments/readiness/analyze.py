"""Summarize planned request windows and observed Kubernetes events."""

import argparse
import collections
import datetime
import json
import math
import statistics
from pathlib import Path

WINDOW = 5
LATENCY_LIMIT = 0.250
THROUGHPUT_FRACTION = 0.95
MAX_SCHEDULER_LAG = 0.050


def percentile(values, p):
    order = sorted(values)
    return order[math.ceil(p * len(order)) - 1] if order else None


def epoch(value):
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def eligible(window, rate):
    return (window["success_p99_seconds"] is not None
            and window["success_p99_seconds"] <= LATENCY_LIMIT
            and window["completed_success_rps"] >= rate * THROUGHPUT_FRACTION)


def summarize(path, expected_burst_seconds):
    run = json.loads((path / "requests.json").read_text())
    burst = run["phases"]["burst"]
    onset = burst["start"]
    rows = run["requests"]
    counts = collections.Counter(str(r["status"]) for r in rows if r["phase"] == "burst")
    windows = []
    success = [r for r in rows if r["status"] == 200]
    for start in range(0, burst["seconds"], WINDOW):
        lo = onset + start
        hi = lo + WINDOW
        cohort = [r for r in success if lo <= r["scheduled"] < hi]
        completed = sum(lo <= r["started"] + r["seconds"] < hi for r in success)
        windows.append({
            "burst_window_start_seconds": start,
            "success_p99_seconds": percentile([r["seconds"] for r in cohort], 0.99),
            "completed_success_rps": completed / WINDOW,
        })
    recovery = next(
        (first["burst_window_start_seconds"] + 2 * WINDOW
         for first, second in zip(windows, windows[1:])
         if eligible(first, burst["rps"]) and eligible(second, burst["rps"])),
        None,
    )
    snapshots = [json.loads(line) for line in (path / "kubernetes.jsonl").read_text().splitlines()]
    initial = set()
    ready_observed = {}
    ready_durations = {}
    hpa_time = None
    valid_cpu_samples = 0
    peak_desired_replicas = 0
    expected = sum(p["seconds"] * p["rps"] for p in run["phases"].values())
    for snap in snapshots:
        when = snap["at"]
        for item in snap.get("items", []):
            kind = item["kind"]
            status = item.get("status", {})
            name = item["metadata"]["name"]
            if kind == "HorizontalPodAutoscaler":
                if any(
                    metric.get("resource", {}).get("current", {}).get("averageUtilization") is not None
                    for metric in status.get("currentMetrics", [])
                ):
                    valid_cpu_samples += 1
                peak_desired_replicas = max(peak_desired_replicas, status.get("desiredReplicas", 0))
                if when >= onset and status.get("desiredReplicas", 0) > 2 and hpa_time is None:
                    hpa_time = when
            if kind == "Pod" and name != "load":
                if when < onset:
                    initial.add(name)
                containers = status.get("containerStatuses", [])
                ready = next((c for c in status.get("conditions", [])
                              if c["type"] == "Ready" and c["status"] == "True"), None)
                if ready and containers and name not in ready_durations:
                    running = containers[0]["state"].get("running")
                    if running:
                        ready_durations[name] = epoch(ready["lastTransitionTime"]) - epoch(running["startedAt"])
            if kind == "EndpointSlice" and when >= onset:
                for endpoint in item.get("endpoints", []):
                    name = endpoint.get("targetRef", {}).get("name")
                    if name and endpoint["conditions"].get("ready") and name not in initial:
                        ready_observed.setdefault(name, when)
    pod = min(ready_observed, key=ready_observed.get) if ready_observed else None
    lag = percentile([r["started"] - r["scheduled"] for r in rows], 0.99)
    return {
        "label": path.name,
        "readiness_delay": run["readiness_delay"],
        "burst_duration_seconds": burst["seconds"],
        "expected_requests": expected,
        "recorded_requests": len(rows),
        "scheduler_p99_lag_seconds": lag,
        "initial_pods": sorted(initial),
        "hpa_cpu_samples": valid_cpu_samples,
        "snapshot_errors": sum("error" in snap for snap in snapshots),
        "peak_desired_replicas": peak_desired_replicas,
        "warm_success_p99_seconds": percentile([r["seconds"] for r in success if r["phase"] == "warm"], 0.99),
        "first_scale_out_seconds": hpa_time - onset if hpa_time is not None else None,
        "first_new_endpoint_seconds": ready_observed[pod] - onset if pod else None,
        "first_new_pod_start_to_ready_seconds": ready_durations.get(pod),
        "burst_status_counts": dict(counts),
        "burst_success_p99_seconds": percentile([r["seconds"] for r in success if r["phase"] == "burst"], 0.99),
        "recovery_seconds": recovery,
        "windows": windows,
        "basic_checks_pass": (
            burst["seconds"] == expected_burst_seconds
            and len(rows) == expected and lag is not None and lag <= MAX_SCHEDULER_LAG
            and len(initial) == 2 and valid_cpu_samples > 0 and hpa_time is not None
            and pod is not None and pod in ready_durations
            and abs(ready_durations[pod] - run["readiness_delay"]) <= 4
        ),
    }


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("runs", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--burst-seconds", type=int, default=120)
    args = cli.parse_args()
    summaries = [summarize(p.parent, args.burst_seconds) for p in sorted(args.runs.glob("*/requests.json"))]
    if not summaries:
        cli.error("No completed runs found")
    args.output.write_text(json.dumps(summaries, indent=2) + "\n")
    for item in summaries:
        print({k: v for k, v in item.items() if k != "windows"})
    for delay in (0, 20):
        group = [r for r in summaries if r["readiness_delay"] == delay and r["basic_checks_pass"]]
        if group:
            print(f"{delay}s delay: {len(group)} valid trials; median first new endpoint "
                  f"{statistics.median(r['first_new_endpoint_seconds'] for r in group):.1f}s")


if __name__ == "__main__":
    main()
