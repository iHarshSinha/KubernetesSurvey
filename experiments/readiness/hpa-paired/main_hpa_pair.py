"""Run one scheduled stock HPA pair and preserve its raw timing records."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import statistics
import subprocess
import threading
import time

import run_hpa
import smoke_offnode as offnode
import timing_smoke
from scripted_batch import load_frozen, read, write

harness = run_hpa.harness
CLIENT = """
import runpy, sys, time
launch, config = float(sys.argv[1]), sys.argv[2]
while (remaining := launch - time.time()) > 0:
    time.sleep(remaining)
script = "/code/diagnostic_workload.py"
sys.path.insert(0, "/code")
sys.argv = [script, "load", config]
runpy.run_path(script, run_name="__main__")
"""


def read_polls(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream if line.endswith("\n")]


def common_refreshes(polls, initial):
    """A common refresh advances every starting pod since the preceding marker."""
    marked = {}
    markers = []
    for poll in polls:
        stamps = {pod["metadata"]["name"]: timing_smoke.epoch(pod["timestamp"])
                  for pod in poll.get("metrics", {}).get("items", [])
                  if pod["metadata"]["name"] in initial}
        if stamps.keys() == set(initial) and all(stamp > marked.get(name, -math.inf)
                                                  for name, stamp in stamps.items()):
            markers.append(poll["metrics_after"])
            marked = stamps
    return markers


def choose_launch(markers, now, target_phase, warm_seconds):
    period = statistics.median(b - a for a, b in zip(markers, markers[1:]))
    cycles = math.ceil((now + 3 + 1 + warm_seconds - markers[-1] - target_phase) / period)
    # The diagnostic generator schedules its first arrival after a one-second lead-in.
    return markers[-1] + cycles * period + target_phase - warm_seconds - 1


def planned_launch(path, initial, target_phase, warm_seconds):
    deadline = time.monotonic() + 65
    while time.monotonic() < deadline:
        markers = common_refreshes(read_polls(path), initial) if path.exists() else []
        if len(markers) >= 2:
            return choose_launch(markers, time.time(), target_phase, warm_seconds)
        time.sleep(1)
    # A missing marker is a phase deviation; the deadline outcome is still usable.
    return time.time() + 2


def summarize(path, study):
    config = read(path / "config.json")
    run = read(path / "requests.json")
    trace = study["standard_trace"]
    expected_phases = trace["phases"]
    phases = run["phases"]
    rows = run["requests"]
    onset = phases["burst"]["start"]
    wall_onset = run["clock"]["wall"] + onset - run["clock"]["monotonic"]
    grouped = {phase: [row for row in rows if row["phase"] == phase]
               for phase, _, _ in expected_phases}
    checks = {
        "no_scripted_scale": run["scale"] is None,
        "phase_counts": Counter(row["phase"] for row in rows) ==
        {phase: seconds * rate for phase, seconds, rate in expected_phases},
        "request_schedule": all(
            phases[phase]["seconds"] == seconds and phases[phase]["rps"] == rate
            and all(abs(row["scheduled"] - (phases[phase]["start"] + i / rate)) < 1e-6
                    for i, row in enumerate(grouped[phase]))
            for phase, seconds, rate in expected_phases
        ),
    }
    if not rows:
        raise RuntimeError("The client recorded no arrivals.")
    lags = sorted(row["started"] - row["scheduled"] for row in rows)
    lag = 1000 * lags[(99 * len(lags) - 1) // 100]
    checks["dispatch"] = lag <= trace["dispatch_p99_limit_ms"]

    polls = read_polls(path / "metrics-state.jsonl")
    statuses = [item for poll in polls for item in poll.get("state", {}).get("items", [])
                if item["kind"] == "HorizontalPodAutoscaler" and item["metadata"]["name"] == "work"]
    pods = [item for poll in polls for item in poll.get("state", {}).get("items", [])
            if item["kind"] == "Pod"]
    checks["readiness_and_mode"] = bool(statuses) and all(item["spec"] == config["hpa_spec"] for item in statuses)
    checks["placement"] = all(
        pod["spec"].get("nodeName") in (None, config["load_node"] if pod["metadata"]["name"] == "load"
                                        else config["work_node"])
        for pod in pods
    )
    initial = set(config["initial_pods"])
    absence_samples = 0
    for poll in polls:
        if "state" not in poll:
            continue
        ready = {
            endpoint["targetRef"]["name"] for item in poll["state"]["items"]
            if item["kind"] == "EndpointSlice"
            and item["metadata"]["labels"].get("kubernetes.io/service-name") == "work"
            for endpoint in item["endpoints"] if endpoint["conditions"].get("ready")
        }
        absence_samples += int(not initial <= ready)
    restarted = sorted({pod["metadata"]["name"] for pod in pods
                        if pod["metadata"]["name"] != "load"
                        and any(c.get("restartCount", 0) for c in pod["status"].get("containerStatuses", ()))})
    markers = [point for point in common_refreshes(polls, initial) if point <= wall_onset]
    phase_offset = wall_onset - markers[-1] if markers else None
    assigned = study["hpa"]["phase"][config["phase"]]
    low, high = assigned["bounds_s"]
    in_phase = phase_offset is not None and low <= phase_offset < high

    first_scale = next((row["status"] for row in statuses
                        if row.get("status", {}).get("desiredReplicas", 0) > trace["starting_replicas"]
                        and row["status"].get("lastScaleTime")), None)
    action = timing_smoke.epoch(first_scale["lastScaleTime"]) - wall_onset if first_scale else None
    burst = grouped["burst"]
    deadline = trace["deadline_s"]

    def counts(cohort):
        return {"offered": len(cohort),
                "on_time": sum(row["status"] == 200 and row["finished"] - row["scheduled"] <= deadline
                               for row in cohort)}

    start, end = study["hpa"]["after_action_window_s"]
    aligned = None
    if action is not None:
        qualifying = [row for row in burst if onset + action + start <= row["scheduled"] < onset + action + end]
        aligned = {**counts(qualifying),
                   "complete": action + start >= 0 and action + end <= phases["burst"]["seconds"]
                   and len(qualifying) == (end - start) * phases["burst"]["rps"]}
    width = 5
    cohort_size = phases["burst"]["rps"] * width
    good = [counts(burst[i:i + cohort_size])["on_time"] >= 190 for i in range(0, len(burst), cohort_size)]
    recovery = next(((i + 2) * width for i, (a, b) in enumerate(zip(good, good[1:])) if a and b), None)
    new_reply = min((r["finished"] - onset for r in burst if r["status"] == 200
                     and r["pod"] and r["pod"] not in initial), default=None)
    return {
        "checks": checks, "burst": counts(burst), "warm": counts(grouped["warm"]),
        "after_action": aligned, "dispatch_p99_ms": lag, "phase_offset_s": phase_offset,
        "in_assigned_phase": in_phase, "first_action_burst_s": action,
        "first_desired_replicas": first_scale["desiredReplicas"] if first_scale else None,
        "peak_desired_replicas": max((r.get("status", {}).get("desiredReplicas", 0) for r in statuses), default=None),
        "first_new_reply_burst_s": new_reply, "recovery_s": recovery,
        "poll_errors": sum("error" in point for point in polls),
        "initial_endpoint_absence_polls": absence_samples, "restarted_work_pods": restarted,
    }


def cleanup(namespace):
    harness.kubectl(namespace, "delete", "hpa/work", "--ignore-not-found")
    if harness.kubectl(namespace, "get", "deployment/work", "--ignore-not-found", "-o", "name").strip():
        harness.kubectl(namespace, "scale", "deployment/work", "--replicas=0")
        harness.kubectl(namespace, "wait", "--for=delete", "pod", "-l", "app=paired-work",
                        "--timeout=60s", timeout=70)
    harness.kubectl(namespace, "delete", "pod/load", "--ignore-not-found", "--grace-period=2", "--timeout=60s", timeout=70)


def trial(path, entry, gate, study, nodes, source, metrics):
    path.mkdir()
    namespace = f"offnode-hpa-main-{time.time_ns()}"
    harness.kubectl(namespace, "create", "namespace", namespace)
    try:
        offnode.create_smoke_resources(namespace, *nodes, source, 2, gate)
        harness.kubectl(namespace, "delete", "rolebinding/scale-work")
        harness.kubectl(namespace, "wait", "--for=condition=Ready", "pod/load", "--timeout=120s", timeout=130)
        harness.kubectl(namespace, "rollout", "status", "deployment/work", "--timeout=120s", timeout=130)
        initial = offnode.wait_for_endpoints(namespace, nodes[1]["metadata"]["name"], 2)
        service = harness.read_json(namespace, "get", "service/work")
        address = harness.kubectl(namespace, "exec", "load", "--", "python", "-c",
                                  'import socket; print(socket.gethostbyname("work"))').strip()
        if address != service["spec"]["clusterIP"]:
            raise RuntimeError("Load pod did not resolve the work ClusterIP.")
        trace = study["standard_trace"]["phases"]
        workload = {"phases": trace, "scale_at": None}
        config = {"namespace": namespace, "initial_pods": sorted(initial), "readiness_delay_s": gate,
                  "phase": entry["phase"], "load_node": nodes[0]["metadata"]["name"],
                  "work_node": nodes[1]["metadata"]["name"], "hpa_spec": run_hpa.SCALER,
                  "metrics_server": metrics, "service_cluster_ip": address, **workload}
        write(path / "config.json", config)
        harness.apply(namespace, harness.resource("autoscaling/v2", "HorizontalPodAutoscaler",
                                                  "work", spec=run_hpa.SCALER))
        stop = threading.Event()
        collector = threading.Thread(target=timing_smoke.watch_metrics, args=(namespace, path, stop))
        collector.start()
        try:
            write(path / "hpa-preflight.json", run_hpa.wait_for_cpu(namespace))
            phase = study["hpa"]["phase"][entry["phase"]]
            warm_seconds = next(seconds for name, seconds, _ in trace if name == "warm")
            launch = planned_launch(path / "metrics-state.jsonl", initial, phase["target_s"], warm_seconds)
            before = harness.clock_probe(namespace)
            write(path / "planned-launch.json", {"launch_wall_s": launch,
                                                 "phase_target_s": phase["target_s"]})
            raw = harness.kubectl(namespace, "exec", "load", "--", "python", "-c", CLIENT,
                                   str(launch), json.dumps(workload), timeout=180)
            (path / "requests.json").write_text(raw)
            write(path / "clock.json", [before, harness.clock_probe(namespace)])
        finally:
            stop.set()
            collector.join()
        write(path / "events.json", harness.read_json(namespace, "get", "events"))
        diagnostics = {}
        for pod in harness.read_json(namespace, "get", "pods", "-l", "app=paired-work")["items"]:
            name = pod["metadata"]["name"]
            try:
                diagnostics[name] = harness.kubectl(namespace, "logs", name, "-c", "work")
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                diagnostics[name] = {"error": str(error)}
        write(path / "work-diagnostics.json", diagnostics)
        result = summarize(path, study)
        write(path / "summary.json", result)
        if not all(result["checks"].values()):
            raise RuntimeError(f"Technical verification failed: {result['checks']}")
        return result
    finally:
        cleanup(namespace)


def gap(normal, delayed):
    return 100 * (normal["on_time"] / normal["offered"] - delayed["on_time"] / delayed["offered"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("schedule", type=Path)
    parser.add_argument("pair", type=int)
    args = parser.parse_args()
    study = load_frozen(args.schedule)
    entry = next(row for row in study["hpa"]["schedule"] if row["pair"] == args.pair)
    harness.CONTEXT = offnode.CONTEXT
    nodes = [harness.read_json("default", "get", "node", name)
             for name in (offnode.CONTEXT, f"{offnode.CONTEXT}-m02")]
    metrics_server = harness.read_json("kube-system", "get", "deployment/metrics-server")
    metrics_container = next(c for c in metrics_server["spec"]["template"]["spec"]["containers"]
                             if c["name"] == "metrics-server")
    metrics = {"image": metrics_container["image"], "args": metrics_container["args"]}
    if "--metric-resolution=15s" not in metrics["args"]:
        raise RuntimeError("The frozen HPA run requires 15-second Metrics Server resolution.")
    source = Path(offnode.__file__).with_name("diagnostic_workload.py").read_text()
    args.output.mkdir(parents=True)
    write(args.output / "batch.json", {
        "pair": args.pair, "schedule_sha256": sha256(args.schedule.read_bytes()).hexdigest(),
        "workload_image": harness.IMAGE, "nodes": nodes,
        "source_sha256": {
            name: sha256(Path(path).read_bytes()).hexdigest() for name, path in {
                "runner": __file__, "timing": timing_smoke.__file__, "placement": offnode.__file__,
                "diagnostics": Path(offnode.__file__).with_name("diagnostic_workload.py"),
                "workload": Path(harness.__file__).with_name("workload.py"),
            }.items()
        },
    })
    for attempt in (1, 2):
        attempt_path = args.output / f"attempt-{attempt:02}"
        attempt_path.mkdir()
        results = {}
        for gate in entry["readiness_order_s"]:
            print(f"HPA pair {args.pair} attempt {attempt}: gate={gate}s phase={entry['phase']}", flush=True)
            try:
                results[str(gate)] = trial(attempt_path / f"{gate}s", entry, gate, study, nodes, source, metrics)
            except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
                write(attempt_path / "retry.json", {"failing_gate_s": gate, "reason": str(error)})
                print(f"HPA pair {args.pair}: {error}", flush=True)
                break
        if len(results) == 2:
            normal, delayed = results["0"], results["20"]
            aligned = (normal["after_action"], delayed["after_action"])
            aligned_gap = gap(*aligned) if all(row and row["complete"] for row in aligned) else None
            write(args.output / "summary.json", {
                "pair": args.pair, "accepted_attempt": attempt, "phase": entry["phase"],
                "gate_order_s": entry["readiness_order_s"], "trials": results,
                "normal_minus_delayed_pp": gap(normal["burst"], delayed["burst"]),
                "action_relative_gap_pp": aligned_gap,
                "both_in_assigned_phase": normal["in_assigned_phase"] and delayed["in_assigned_phase"],
            })
            return
    raise RuntimeError(f"HPA pair {args.pair} needs troubleshooting after two technical attempts.")


if __name__ == "__main__":
    main()
