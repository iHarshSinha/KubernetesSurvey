"""Summarize capacity milestones and within-pair deadline-success differences."""

import argparse
from datetime import datetime
import json
from pathlib import Path
from statistics import median


def read_json(path):
    return json.loads(path.read_text())


def epoch(timestamp):
    return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).timestamp()


def deadline_share(rows, deadline):
    return sum(r["status"] == 200 and r["finished"] - r["scheduled"] <= deadline for r in rows) / len(rows)


def summarize(path, protocol):
    config = read_json(path / "config.json")
    result = read_json(path / "requests.json")
    validity = read_json(path / "validation.json")
    events = read_json(path / "events.json")["items"]
    states = [json.loads(line) for line in (path / "state.jsonl").read_text().splitlines()]
    responses = [row for row in result["requests"] if row["phase"] == "burst"]
    phase = result["phases"]["burst"]
    onset = phase["start"]
    rate = phase["rps"]
    if len(responses) != rate * protocol["burst_seconds"] or rate != protocol["burst_rate"]:
        raise ValueError(f"{path.name}: incomplete burst or mismatched rate")
    update = result["scale"]
    target = protocol["scale_at_s"]
    width = protocol["primary_window_after_target_s"]
    deadline = protocol["deadline_s"]
    if abs(update["target"] - onset - target) > 1e-6 or update["replicas"] != protocol["target_replicas"]:
        raise ValueError(f"{path.name}: scale request differs from protocol")
    if validity["replica_specs"] != [2, 4] or validity["has_hpa"] or validity["state_errors"]:
        raise ValueError(f"{path.name}: control plane state differs from protocol")

    primary = [row for row in responses if target <= row["scheduled"] - onset < target + width]
    if len(primary) != width * rate:
        raise ValueError(f"{path.name}: primary window does not contain the planned arrivals")
    before = [row for row in responses if row["scheduled"] - onset < target]
    after = [row for row in responses if row["scheduled"] - onset >= target + width]
    original_pods = set(config["initial_pods"])
    wall_onset = result["clock"]["wall"] + onset - result["clock"]["monotonic"]
    first_ready, first_endpoint, started = {}, {}, {}
    missing_original_ready_samples = 0
    original_pods_by_uid = {}
    for state in states:
        pods = [i for i in state["items"] if i["kind"] == "Pod"
                and i["metadata"].get("labels", {}).get("app") == "paired-work"]
        for pod in pods:
            name = pod["metadata"]["name"]
            ready = next((condition for condition in pod["status"].get("conditions", ())
                          if condition["type"] == "Ready"), {})
            if name in original_pods:
                original_pods_by_uid[pod["metadata"]["uid"]] = name
                if state["host_after"] >= wall_onset and ready.get("status") != "True":
                    missing_original_ready_samples += 1
            elif ready.get("status") == "True":
                work = next(c for c in pod["status"]["containerStatuses"] if c["name"] == "work")
                first_ready.setdefault(name, epoch(ready["lastTransitionTime"]) - wall_onset)
                started.setdefault(name, epoch(work["state"]["running"]["startedAt"]) - wall_onset)
        for item in state["items"]:
            if item["kind"] == "EndpointSlice" and item["metadata"]["labels"]["kubernetes.io/service-name"] == "work":
                for endpoint in item["endpoints"]:
                    name = endpoint["targetRef"]["name"]
                    if endpoint["conditions"].get("ready") and name not in original_pods:
                        first_endpoint.setdefault(name, [state["host_before"] - wall_onset,
                                                         state["host_after"] - wall_onset])
    first_response = {}
    for row in sorted(responses, key=lambda r: r["finished"]):
        if row["status"] == 200 and row["pod"] and row["pod"] not in original_pods:
            first_response.setdefault(row["pod"], row["finished"] - onset)
    startup_logs = read_json(path / "work-logs.json")
    known_new_pods = (first_ready.keys() | first_endpoint.keys() | first_response.keys() | startup_logs.keys()) - original_pods
    pods = [{
        "pod": name, "container_started_s": started.get(name), "ready_s": first_ready.get(name),
        "work_socket_listening_s": json.loads(startup_logs[name].splitlines()[0])["started"] - onset
        if startup_logs.get(name) else None,
        "endpoint_poll_s": first_endpoint.get(name), "first_reply_s": first_response.get(name),
    } for name in sorted(known_new_pods)]
    statuses = {}
    for row in responses:
        status = str(row["status"])
        statuses[status] = statuses.get(status, 0) + 1
    time_to_first_reply = min(first_response.values(), default=None)
    categories = {}
    for event in events:
        start = event.get("firstTimestamp")
        uid = event["involvedObject"].get("uid")
        if (uid in original_pods_by_uid and event["reason"] == "Unhealthy" and start
                and wall_onset - config["phases"][0][1] <= epoch(start) <= wall_onset + phase["seconds"]):
            message = event["message"]
            categories[message] = categories.get(message, 0) + 1
    clock = read_json(path / "clock.json")
    return {
        "trial": path.name, "delay": config["delay"], "request_count": len(responses),
        "primary_count": len(primary), "primary_on_time": deadline_share(primary, deadline),
        "pre_scale_on_time": deadline_share(before, deadline), "late_on_time": deadline_share(after, deadline),
        "burst_on_time": deadline_share(responses, deadline),
        "burst_success": sum(row["status"] == 200 for row in responses) / len(responses),
        "burst_statuses": statuses,
        "scale_sent_s": update["sent"] - onset, "scale_ack_s": update["received"] - onset,
        "first_new_reply_after_scale_s": time_to_first_reply - (update["sent"] - onset)
        if time_to_first_reply is not None else None,
        "dispatch_p99_s": validity["dispatch_p99_s"], "warm_on_time": validity["warm_on_time"],
        "warm_success": validity["warm_success"], "warm_offered": validity["warm_offered"],
        "original_pod_unready_samples": missing_original_ready_samples,
        "original_pod_probe_events": categories,
        "load_minus_host_clock_brackets_s": [
            [check["load_wall"] - check["host_after"], check["load_wall"] - check["host_before"]]
            for check in clock
        ],
        "new_pods": pods,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run", type=Path)
    args = cli.parse_args()
    protocol = read_json(args.run / "protocol.json")
    entries = protocol["schedule"]
    trials = [summarize(args.run / entry["label"], protocol) for entry in entries]
    pairs = []
    for index in sorted({entry["pair"] for entry in entries}):
        group = sorted((trial for entry, trial in zip(entries, trials) if entry["pair"] == index),
                       key=lambda trial: trial["delay"])
        normal, delayed = group
        if [normal["delay"], delayed["delay"]] != [0, 20]:
            raise ValueError(f"Unexpected readiness conditions in pair {index}")
        pairs.append({
            "pair": index, "normal_trial": normal["trial"], "delayed_trial": delayed["trial"],
            "primary_delta_pp": 100 * (delayed["primary_on_time"] - normal["primary_on_time"]),
            "burst_delta_pp": 100 * (delayed["burst_on_time"] - normal["burst_on_time"]),
            "scale_send_separation_ms": 1000 * abs(delayed["scale_sent_s"] - normal["scale_sent_s"]),
            "first_new_reply_delta_s": delayed["first_new_reply_after_scale_s"] - normal["first_new_reply_after_scale_s"]
            if all(trial["first_new_reply_after_scale_s"] is not None for trial in group) else None,
        })
    print(json.dumps({"trials": trials, "pairs": pairs, "median_primary_delta_pp":
                      median(pair["primary_delta_pp"] for pair in pairs)}, indent=2))


if __name__ == "__main__":
    main()
