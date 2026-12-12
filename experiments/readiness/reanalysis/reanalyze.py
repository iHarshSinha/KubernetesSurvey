"""Generate timeline and recovery tables from the archived 120-second pilot."""

import argparse
from collections import Counter
from datetime import datetime
import json
import math
from pathlib import Path

WINDOW = 5
LATENCY_LIMIT = 0.250
REQUIRED_SHARE = 0.95


def epoch(timestamp):
    return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).timestamp()


def read_trial(path):
    run = json.loads((path / "requests.json").read_text())
    snapshots = [json.loads(line) for line in (path / "kubernetes.jsonl").read_text().splitlines()]
    events = json.loads((path / "events.json").read_text())["items"]
    return run, snapshots, events


def first_recovery(windows):
    return next((index * WINDOW for index, (left, right) in enumerate(
        zip(windows, windows[1:]), start=2
    ) if left and right), None)


def recovery_times(run):
    burst = run["phases"]["burst"]
    onset = burst["start"]
    successful = [row for row in run["requests"] if row["status"] == 200]
    original, aligned, deadline = [], [], []
    for offset in range(0, burst["seconds"], WINDOW):
        start, end = onset + offset, onset + offset + WINDOW
        offered = [row for row in run["requests"] if start <= row["scheduled"] < end]
        if len(offered) != burst["rps"] * WINDOW:
            raise ValueError(f"Incomplete burst window at {offset} s: {len(offered)} arrivals")
        cohort = [row for row in offered if row["status"] == 200]
        latencies = sorted(row["seconds"] for row in cohort)
        p99_pass = bool(latencies) and latencies[math.ceil(0.99 * len(latencies)) - 1] <= LATENCY_LIMIT
        completions = sum(start <= row["started"] + row["seconds"] < end for row in successful)
        on_time = sum(
            row["started"] - row["scheduled"] + row["seconds"] <= LATENCY_LIMIT for row in cohort
        )
        minimum = math.ceil(REQUIRED_SHARE * len(offered))
        original.append(p99_pass and completions >= minimum)
        aligned.append(p99_pass and len(cohort) >= minimum)
        deadline.append(on_time >= minimum)
    return tuple(first_recovery(windows) for windows in (original, aligned, deadline))


def readiness_timeline(run, snapshots, events):
    onset = run["phases"]["burst"]["start"]
    observations = [(snapshot["at"], item) for snapshot in snapshots for item in snapshot.get("items", ())]
    pods = [(at, item) for at, item in observations if item["kind"] == "Pod" and item["metadata"]["name"] != "load"]
    initial = {pod["metadata"]["name"]: pod["metadata"]["uid"] for at, pod in pods if at < onset}
    if len(initial) != 2:
        raise ValueError(f"Expected two original pods, found {len(initial)}")

    scale_poll, hpa = next(
        (at, item["status"]) for at, item in observations
        if at >= onset and item["kind"] == "HorizontalPodAutoscaler" and item["status"]["desiredReplicas"] > 2
    )
    last_scale = epoch(hpa["lastScaleTime"])
    endpoint_poll, endpoint_pod = next(
        (at, endpoint["targetRef"]["name"]) for at, item in observations
        if at >= onset and item["kind"] == "EndpointSlice"
        for endpoint in item.get("endpoints", ())
        if endpoint["conditions"].get("ready") and endpoint.get("targetRef", {}).get("name")
        and endpoint["targetRef"]["name"] not in initial
    )
    status, ready_at = next(
        (pod["status"], epoch(condition["lastTransitionTime"])) for _, pod in pods
        if pod["metadata"]["name"] == endpoint_pod
        for condition in pod["status"].get("conditions", ())
        if condition["type"] == "Ready" and condition["status"] == "True"
    )
    started_at = epoch(status["containerStatuses"][0]["state"]["running"]["startedAt"])
    replies = [
        (row["started"] + row["seconds"], row["pod"]) for row in run["requests"]
        if row["phase"] == "burst" and row["status"] == 200 and row["pod"] and row["pod"] not in initial
    ]
    first_reply, first_reply_pod = min(replies)
    first_matched_reply = min(at for at, pod in replies if pod == endpoint_pod)
    first_unready = min((
        at for at, pod in pods if onset <= at < scale_poll and pod["metadata"]["name"] in initial
        if any(condition["type"] == "Ready" and condition["status"] == "False"
               for condition in pod["status"].get("conditions", ()))
    ), default=None)
    probe_timeouts = tuple(sorted(
        (epoch(event["firstTimestamp"]) - onset, event["involvedObject"]["name"])
        for event in events
        if event["reason"] == "Unhealthy" and "awaiting headers" in event["message"]
        and event["involvedObject"].get("uid") in initial.values() and event.get("firstTimestamp")
        and onset <= epoch(event["firstTimestamp"]) < last_scale
    ))
    times = tuple(at - onset for at in (
        last_scale, scale_poll, started_at, ready_at, endpoint_poll, first_reply, first_matched_reply
    ))
    return times, hpa["desiredReplicas"], first_reply_pod == endpoint_pod, (
        first_unready - onset if first_unready is not None else None
    ), probe_timeouts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path)
    args = parser.parse_args()
    trials = []
    for path in args.runs.glob("*/requests.json"):
        run, snapshots, events = read_trial(path.parent)
        trials.append((run["phases"]["warm"]["start"], path.parent.name, run, snapshots, events))
    if not trials:
        parser.error("No completed trial directories found")
    timelines, recoveries, probe_events = [], [], []
    for _, label, run, snapshots, events in sorted(trials):
        times, desired, same_pod, first_unready, timeouts = readiness_timeline(run, snapshots, events)
        stamp = [f"{at:.2f}" for at in times]
        timelines.append((label, str(desired), *stamp[:5], stamp[5], "same pod" if same_pod else stamp[6]))
        warm = Counter(row["status"] for row in run["requests"] if row["phase"] == "warm")
        burst = Counter(row["status"] for row in run["requests"] if row["phase"] == "burst")
        recoveries.append((
            label, str(warm["timeout"]), str(burst[200]), str(burst["timeout"]),
            f"{first_unready:.2f}" if first_unready is not None else "—",
            *(str(value) if value is not None else "—" for value in recovery_times(run)),
        ))
        probe_events.extend((label, pod, f"{at:.2f}") for at, pod in timeouts)

    for headers, rows in (
        (("Trial", "Desired", "HPA status", "HPA poll", "Container start", "Pod Ready",
          "Endpoint poll", "First new reply", "Reply from endpoint pod"), timelines),
        (("Trial", "Warm timeouts", "Burst HTTP 200", "Burst timeouts", "Original pod unready poll",
          "Original recovery", "Aligned p99 + success", "On-time success"), recoveries),
        (("Trial", "Original pod", "First recorded probe header timeout"), probe_events),
    ):
        print("| " + " | ".join(headers) + " |")
        print("| " + " | ".join(["---"] * len(headers)) + " |")
        for row in rows:
            print("| " + " | ".join(row) + " |")
        print()


if __name__ == "__main__":
    main()
