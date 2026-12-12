"""Analyze offer-based deadline success and HPA milestones in the three pairs."""

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
from statistics import median


def read(path):
    return json.loads(path.read_text())


def epoch(timestamp):
    return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).timestamp()


def collect_state(path, initial, wall_onset):
    states = [json.loads(line) for line in (path / "state.jsonl").read_text().splitlines()]
    ready_pods = {}
    ready_endpoints = {}
    first_unready = {}
    initial_uids = set()
    hpa_status = []
    deployment_specs = []
    restart_pods = set()
    for state in states:
        bracket = [state[key] - wall_onset for key in ("host_before", "host_after")]
        for item in state["items"]:
            metadata = item["metadata"]
            kind = item["kind"]
            status = item.get("status", {})
            if kind == "HorizontalPodAutoscaler":
                current = next((m["resource"]["current"].get("averageUtilization")
                                for m in status.get("currentMetrics", ()) if m["resource"]["name"] == "cpu"), None)
                hpa_status.append({
                    "poll_s": bracket, "current": status.get("currentReplicas"), "desired": status.get("desiredReplicas"),
                    "last_scale_s": epoch(status["lastScaleTime"]) - wall_onset if status.get("lastScaleTime") else None,
                    "cpu_percent": current,
                })
            elif kind == "Deployment" and metadata["name"] == "work":
                replicas = item["spec"]["replicas"]
                if not deployment_specs or deployment_specs[-1]["replicas"] != replicas:
                    deployment_specs.append({"replicas": replicas, "poll_s": bracket})
            elif kind == "Pod" and metadata.get("labels", {}).get("app") == "paired-work":
                name = metadata["name"]
                ready = next((c for c in status.get("conditions", ()) if c["type"] == "Ready"), {})
                if any(c["restartCount"] for c in status.get("containerStatuses", ())):
                    restart_pods.add(name)
                if name in initial:
                    initial_uids.add(metadata["uid"])
                    if ready.get("status") != "True":
                        first_unready.setdefault(name, bracket)
                elif ready.get("status") == "True":
                    work = next((c for c in status.get("containerStatuses", ()) if c["name"] == "work"), {})
                    started = work.get("state", {}).get("running", {}).get("startedAt")
                    ready_pods.setdefault(name, {"ready_s": epoch(ready["lastTransitionTime"]) - wall_onset,
                                                 "container_start_s": epoch(started) - wall_onset if started else None})
            elif kind == "EndpointSlice" and metadata.get("labels", {}).get("kubernetes.io/service-name") == "work":
                for endpoint in item["endpoints"]:
                    name = endpoint.get("targetRef", {}).get("name")
                    if endpoint["conditions"].get("ready") and name and name not in initial:
                        ready_endpoints.setdefault(name, bracket)
    return hpa_status, deployment_specs, ready_pods, ready_endpoints, first_unready, initial_uids, sorted(restart_pods)


def rate(rows, deadline):
    on_time = sum(r["status"] == 200 and r["finished"] - r["scheduled"] <= deadline for r in rows)
    return on_time / len(rows)


def summarize(path, plan):
    run = read(path / "requests.json")
    config = read(path / "config.json")
    check = read(path / "validation.json")
    preflight = read(path / "hpa-preflight.json")
    initial = set(config["initial_pods"])
    if not all(check["checks"].values()) or len(initial) != 2 or preflight["spec"] != plan["hpa_spec"]:
        raise ValueError(f"{path.name}: validation or HPA preflight failed")
    phase = run["phases"]["burst"]
    onset = phase["start"]
    wall_onset = run["clock"]["wall"] + onset - run["clock"]["monotonic"]
    burst = [row for row in run["requests"] if row["phase"] == "burst"]
    rg_start, rg_end = plan["primary_window_s"]
    if rg_start != 0 or rg_end != phase["seconds"] or len(burst) != phase["seconds"] * phase["rps"]:
        raise ValueError(f"{path.name}: incomplete primary burst")
    burst.sort(key=lambda row: row["scheduled"])
    rps = phase["rps"]
    if any(abs(row["scheduled"] - (onset + index / rps)) > 1e-6 for index, row in enumerate(burst)):
        raise ValueError(f"{path.name}: arrivals differ from the planned open-loop schedule")
    earlier, later = plan["fixed_comparison_window_s"]
    fixed = burst[earlier*rps:later*rps]
    if len(fixed) != (later - earlier) * phase["rps"]:
        raise ValueError(f"{path.name}: incomplete fixed comparison window")
    deadline = plan["deadline_s"]
    rule = plan["recovery"]
    width = rule["window_s"]
    windows = []
    for start in range(0, phase["seconds"], width):
        cohort = burst[start*rps:(start+width)*rps]
        if len(cohort) != width * phase["rps"]:
            raise ValueError(f"{path.name}: incomplete window beginning at {start}")
        windows.append(rate(cohort, deadline))
    streak = 0
    recovery = None
    for index, fraction in enumerate(windows, 1):
        streak = streak + 1 if fraction >= rule["required_on_time_share"] else 0
        if streak == rule["consecutive_windows"]:
            recovery = index * width
            break

    hpa, deployment, ready, endpoints, unready, initial_uids, restarts = collect_state(path, initial, wall_onset)
    first_scale = next((s for s in hpa if s["desired"] and s["desired"] > 2), None)
    first_reply = {}
    for r in sorted(burst, key=lambda r: r["finished"]):
        if r["status"] == 200 and r["pod"] and r["pod"] not in initial:
            first_reply.setdefault(r["pod"], r["finished"] - onset)
    logs = read(path / "work-logs.json")
    new_names = (ready.keys() | endpoints.keys() | first_reply.keys() | logs.keys()) - initial
    pods = [{"pod": name, **ready.get(name, {}), "endpoint_poll_s": endpoints.get(name),
             "first_reply_s": first_reply.get(name),
             "work_socket_listening_s": json.loads(logs[name].splitlines()[0])["started"] - onset
             if logs.get(name) else None} for name in sorted(new_names)]
    probe_events = []
    scale_events = []
    uid = preflight["metadata"]["uid"]
    for event in read(path / "events.json")["items"]:
        if not (timestamp := event.get("firstTimestamp")):
            continue
        when = epoch(timestamp) - wall_onset
        involved = event["involvedObject"]["uid"]
        if involved in initial_uids and event["reason"] == "Unhealthy" and when >= -config["phases"][0][1]:
            probe_events.append({"first_event_s": when, "message": event["message"]})
        if involved == uid and event["reason"] == "SuccessfulRescale":
            scale_events.append({"first_event_s": when, "message": event["message"]})

    clocks = read(path / "clock.json")
    return {
        "trial": path.name, "delay_s": config["delay"], "warm_success": check["warm_success"],
        "warm_offered": check["warm_offered"], "warm_on_time": check["warm_on_time"],
        "p99_dispatch_lag_s": check["dispatch_p99_s"],
        "burst_statuses": dict(Counter(str(row["status"]) for row in burst)),
        "full_burst_on_time": rate(burst, deadline), "seconds_15_45_on_time": rate(fixed, deadline),
        "final_15_on_time": rate(burst[-15*phase["rps"]:], deadline), "recovery_s": recovery,
        "five_second_on_time": windows,
        "first_hpa_increase": first_scale, "first_new_reply_s": min(first_reply.values(), default=None),
        "peak_desired_during_burst": max((s["desired"] for s in hpa if s["desired"] is not None
                                          and 0 <= s["poll_s"][0] < phase["seconds"]), default=None),
        "deployment_transitions": deployment, "hpa_events": sorted(scale_events, key=lambda e: e["first_event_s"]),
        "new_pods": pods, "starting_pod_unready": unready, "starting_pod_probe_events": probe_events,
        "observed_pod_restarts": restarts, "hpa_cpu_samples": sum(s["cpu_percent"] is not None for s in hpa),
        "load_minus_host_clock_brackets_s": [[check["load_wall"] - check["host_after"],
                                               check["load_wall"] - check["host_before"]] for check in clocks],
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run", type=Path)
    args = cli.parse_args()
    plan = read(args.run / "protocol.json")
    trials = [summarize(args.run / row["label"], plan) for row in plan["schedule"]]
    pairs = []
    for index in sorted({row["pair"] for row in plan["schedule"]}):
        normal, delayed = sorted((t for row, t in zip(plan["schedule"], trials) if row["pair"] == index),
                                 key=lambda t: t["delay_s"])
        if [normal["delay_s"], delayed["delay_s"]] != [0, 20]:
            raise ValueError(f"Pair {index} does not have the planned two conditions")
        pairs.append({"pair": index, "normal": normal["trial"], "delayed": delayed["trial"],
                      "full_burst_delta_pp": 100*(delayed["full_burst_on_time"]-normal["full_burst_on_time"]),
                      "seconds_15_45_delta_pp": 100*(delayed["seconds_15_45_on_time"]-normal["seconds_15_45_on_time"])})
    print(json.dumps({"trials": trials, "pairs": pairs,
                      "median_paired_full_burst_delta_pp": median(p["full_burst_delta_pp"] for p in pairs)}, indent=2))


if __name__ == "__main__":
    main()
