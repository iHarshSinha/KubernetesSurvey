"""Record Metrics API snapshots and the first stock HPA scale action off-node."""

import argparse
from collections import Counter
from datetime import datetime
import json
import subprocess
from pathlib import Path
from statistics import median
import threading
import time

import run_hpa
import smoke_offnode as offnode

harness = run_hpa.harness
PHASES = (("warm", 20, 10), ("burst", 75, 40), ("cool", 5, 10))
POLL_INTERVAL_S = 1.0


def watch_metrics(namespace, output, stop):
    resource = f"/apis/metrics.k8s.io/v1beta1/namespaces/{namespace}/pods"
    with (output / "metrics-state.jsonl").open("w") as stream:
        while not stop.is_set():
            started = time.monotonic()
            point = {"metrics_before": time.time()}
            try:
                point["metrics"] = json.loads(harness.kubectl(namespace, "get", "--raw", resource, timeout=6))
                point["metrics_after"] = time.time()
                point["state_before"] = time.time()
                point["state"] = harness.read_json(namespace, "get", "hpa,deployment,pod,endpointslice")
                point["state_after"] = time.time()
            except (RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
                point["error"] = str(error)
            print(json.dumps(point), file=stream, flush=True)
            stop.wait(max(0.0, POLL_INTERVAL_S - (time.monotonic() - started)))


def epoch(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def summarize(output):
    run = json.loads((output / "requests.json").read_text())
    config = json.loads((output / "config.json").read_text())
    points = [json.loads(line) for line in (output / "metrics-state.jsonl").read_text().splitlines()]
    valid = [point for point in points if "error" not in point]
    initial = set(config["initial_pods"])
    origin = run["phases"]["burst"]["start"]
    wall_origin = run["clock"]["wall"] + (origin - run["clock"]["monotonic"])
    action = None
    metrics = {name: {} for name in initial}
    pods_seen = set()
    for point in valid:
        items = point["state"]["items"]
        hpa = next(obj for obj in items if obj["kind"] == "HorizontalPodAutoscaler")
        status = hpa.get("status", {})
        pods_seen.update(obj["metadata"]["name"] for obj in items
                         if obj["kind"] == "Pod" and obj["metadata"].get("labels", {}).get("app") == "paired-work")
        if action is None and status.get("desiredReplicas", 0) > 2:
            action = {"recorded_scale_wall": epoch(status["lastScaleTime"]),
                      "poll_end_wall": point["state_after"], "desired": status["desiredReplicas"],
                      "aggregate_cpu_utilization": run_hpa.cpu_utilization(hpa)}
        for pod in point["metrics"]["items"]:
            name = pod["metadata"]["name"]
            if name in initial:
                stamp = epoch(pod["timestamp"])
                metrics[name].setdefault(stamp, {
                    "timestamp_wall": stamp, "first_poll_end_wall": point["metrics_after"],
                    "window": pod["window"],
                    "cpu_by_container": {c["name"]: c["usage"]["cpu"] for c in pod["containers"]},
                })

    if action is None:
        raise RuntimeError("No first scale-up status was observed in the HPA timing smoke.")
    action["burst_s"] = action["recorded_scale_wall"] - wall_origin
    new_replies = [row["finished"] - origin for row in run["requests"]
                   if row["phase"] == "burst" and row["status"] == 200 and row["pod"] not in initial]
    if not new_replies:
        raise RuntimeError("No successful burst replies from an added pod.")
    if run["scale"] is not None:
        raise RuntimeError("Unexpected scripted scale patch in the HPA timing smoke.")
    if Counter(row["phase"] for row in run["requests"]) != {name: length * rate for name, length, rate in PHASES}:
        raise RuntimeError("The timing smoke did not record every planned request.")

    samples = {}
    for name, values in sorted(metrics.items()):
        entries = sorted(values.values(), key=lambda sample: sample["timestamp_wall"])
        intervals = [b["timestamp_wall"] - a["timestamp_wall"] for a, b in zip(entries, entries[1:])]
        published = [entry["first_poll_end_wall"] for entry in entries]
        publication_intervals = [b - a for a, b in zip(published, published[1:])]
        before_burst = [entry for entry in entries if entry["first_poll_end_wall"] <= wall_origin]
        before_action = [entry for entry in entries if entry["first_poll_end_wall"] <= action["recorded_scale_wall"]]
        after_burst = [entry for entry in entries if entry["first_poll_end_wall"] > wall_origin]
        if not (intervals and before_burst and after_burst and before_action):
            raise RuntimeError(f"{name}: insufficient Metrics API samples to place the burst and scale action.")
        samples[name] = {
            "distinct_timestamps": len(entries), "median_timestamp_spacing_s": median(intervals),
            "timestamp_spacings_s": intervals, "reported_windows": sorted({entry["window"] for entry in entries}),
            "observed_refresh_spacings_s": publication_intervals,
            "burst_since_last_observed_preburst_refresh_s": wall_origin - before_burst[-1]["first_poll_end_wall"],
            "burst_minus_last_preburst_sample_timestamp_s": wall_origin - before_burst[-1]["timestamp_wall"],
            "first_next_observed_change_after_burst_s": after_burst[0]["first_poll_end_wall"] - wall_origin,
            "last_sample_seen_by_recorded_action": before_action[-1],
            "last_seen_sample_age_at_recorded_action_s": action["recorded_scale_wall"] - before_action[-1]["timestamp_wall"],
        }
    releases = [{sample["first_poll_end_wall"] for sample in pod.values()} for pod in metrics.values()]
    return {
        "polls": len(points), "poll_errors": len(points) - len(valid),
        "common_refresh_polls_for_starting_pods": len(set.intersection(*releases)),
        "any_refresh_polls_for_starting_pods": len(set.union(*releases)),
        "burst_wall": wall_origin, "first_action": action,
        "first_new_reply_burst_s": min(new_replies), "work_pods_seen": sorted(pods_seen), "samples": samples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--replay", action="store_true", help="Summarize the saved files without a cluster.")
    args = parser.parse_args()
    if args.replay:
        print(json.dumps(summarize(args.output), indent=2))
        return

    harness.CONTEXT = offnode.CONTEXT
    metrics_server = harness.read_json("kube-system", "get", "deployment/metrics-server")
    metrics_container = next(c for c in metrics_server["spec"]["template"]["spec"]["containers"]
                             if c["name"] == "metrics-server")
    if "--metric-resolution=15s" not in metrics_container["args"]:
        raise RuntimeError("Metrics Server resolution must be 15 seconds for this smoke test.")
    load_node, work_node = (harness.read_json("default", "get", "node", name)
                            for name in (offnode.CONTEXT, "hpa-readiness-offnode-m02"))
    controllers = harness.read_json("kube-system", "get", "pods", "-l", "component=kube-controller-manager")
    controller_args = [flag for pod in controllers["items"] for c in pod["spec"]["containers"]
                       for flag in c.get("command", []) + c.get("args", [])
                       if flag.startswith("--horizontal-pod-autoscaler-")]

    args.output.mkdir(parents=True)
    namespace = f"offnode-hpa-timing-{int(time.time())}"
    config = {"phases": PHASES, "scale_at": None}
    harness.save(args.output / "config.json", {"namespace": namespace, **config})
    harness.kubectl(namespace, "create", "namespace", namespace)
    source = Path(offnode.__file__).with_name("diagnostic_workload.py").read_text()
    program = offnode.create_smoke_resources(namespace, load_node, work_node, source, 2, 0)
    harness.kubectl(namespace, "delete", "rolebinding/scale-work")
    harness.kubectl(namespace, "wait", "--for=condition=Ready", "pod/load", "--timeout=90s", timeout=95)
    harness.kubectl(namespace, "rollout", "status", "deployment/work", "--timeout=90s", timeout=95)
    initial = offnode.wait_for_endpoints(namespace, work_node["metadata"]["name"], 2)
    harness.save(args.output / "config.json", {
        "namespace": namespace, "initial_pods": sorted(initial), "load_node": load_node["metadata"]["name"],
        "work_node": work_node["metadata"]["name"], "metrics_server_image": metrics_container["image"],
        "metrics_server_args": metrics_container["args"], "explicit_hpa_controller_flags": controller_args,
        "hpa_spec": run_hpa.SCALER, "poll_interval_s": POLL_INTERVAL_S, **config,
    })

    harness.apply(namespace, harness.resource("autoscaling/v2", "HorizontalPodAutoscaler", "work",
                                              spec=run_hpa.SCALER))
    stop = threading.Event()
    collector = threading.Thread(target=watch_metrics, args=(namespace, args.output, stop))
    collector.start()
    try:
        preflight = run_hpa.wait_for_cpu(namespace)
        harness.save(args.output / "hpa-preflight.json", preflight)
        pre_clock = harness.clock_probe(namespace)
        print(f"{namespace}: starting the HPA timing burst", flush=True)
        raw = harness.kubectl(namespace, "exec", "load", "--", "python", f"/code/{program}",
                              "load", json.dumps(config), timeout=120)
        (args.output / "requests.json").write_text(raw)
        harness.save(args.output / "clock.json", [pre_clock, harness.clock_probe(namespace)])
    finally:
        stop.set()
        collector.join()
    harness.save(args.output / "events.json", harness.read_json(namespace, "get", "events"))
    result = summarize(args.output)
    harness.save(args.output / "summary.json", result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
