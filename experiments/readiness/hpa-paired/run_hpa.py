"""Use the paired workload and a stock CPU HPA in a fresh experiment namespace."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

PAIRED = Path(__file__).resolve().parent.parent / "paired"
sys.path.insert(0, str(PAIRED))
import run as harness

SCALER = {
    "scaleTargetRef": {"apiVersion": "apps/v1", "kind": "Deployment", "name": "work"},
    "minReplicas": 2, "maxReplicas": 8,
    "metrics": [{"type": "Resource", "resource": {
        "name": "cpu", "target": {"type": "Utilization", "averageUtilization": 65},
    }}],
}


def cpu_utilization(hpa):
    for metric in hpa.get("status", {}).get("currentMetrics", ()):
        resource = metric.get("resource", {})
        if resource.get("name") == "cpu":
            return resource.get("current", {}).get("averageUtilization")
    return None


def wait_for_cpu(namespace):
    deadline = time.monotonic() + 100
    while time.monotonic() < deadline:
        hpa = harness.read_json(namespace, "get", "hpa/work")
        status = hpa.get("status", {})
        if cpu_utilization(hpa) is not None and status.get("currentReplicas") == status.get("desiredReplicas") == 2:
            return hpa
        time.sleep(1)
    raise RuntimeError("HPA did not report usable CPU data with two replicas before warm-up")


def trial(namespace, output, entry, trace):
    label, delay = entry["label"], entry["delay"]
    path = output / label
    path.mkdir()
    print(f"{label}: starting two pods with {delay}s gate", flush=True)
    harness.kubectl(namespace, "delete", "hpa/work", "--ignore-not-found", "--timeout=35s")
    original = harness.deploy(namespace, delay, 2)
    harness.apply(namespace, harness.resource("autoscaling/v2", "HorizontalPodAutoscaler", "work", spec=SCALER))
    harness.save(path / "hpa-preflight.json", wait_for_cpu(namespace))
    config = {"phases": trace, "scale_at": None}
    harness.save(path / "config.json", {"delay": delay, "initial_pods": original, **config})
    pre_clock = harness.clock_probe(namespace)
    stop = threading.Event()
    watch = threading.Thread(target=harness.monitor, args=(namespace, path / "state.jsonl", stop))
    watch.start()
    print(f"{label}: collecting the warm phase and burst", flush=True)
    try:
        raw = harness.kubectl(namespace, "exec", "load", "--", "python", "/code/workload.py", "load",
                              json.dumps(config), timeout=trace[1][1]+55)
        (path / "requests.json").write_text(raw)
    finally:
        stop.set()
        watch.join()
    harness.save(path / "clock.json", [pre_clock, harness.clock_probe(namespace)])
    harness.save(path / "events.json", harness.read_json(namespace, "get", "events"))
    pods = harness.read_json(namespace, "get", "pods", "-l", "app=paired-work")["items"]
    logs = {pod["metadata"]["name"]: harness.kubectl(namespace, "logs", pod["metadata"]["name"], "-c", "work")
            for pod in pods}
    harness.save(path / "work-logs.json", logs)
    validate(path, json.loads(raw), trace)


def validate(path, run, trace):
    from collections import Counter
    import math

    rows = run["requests"]
    phases = Counter(row["phase"] for row in rows)
    starts = run["phases"]
    states = [json.loads(line) for line in (path / "state.jsonl").read_text().splitlines()]
    loads = [item for state in states for item in state.get("items", [])
             if item["kind"] == "HorizontalPodAutoscaler"]
    logs = json.loads((path / "work-logs.json").read_text())
    boot = [json.loads(log.splitlines()[0]) for log in logs.values() if log]
    lag = sorted(row["started"] - row["scheduled"] for row in rows)[math.ceil(0.99 * len(rows))-1]
    checks = {
        "expected_trace": all(starts[phase]["seconds"] == length and starts[phase]["rps"] == rate
                              and phases[phase] == length * rate for phase, length, rate in trace),
        "no_scripted_scale": run["scale"] is None,
        "hpa_config_and_cpu": bool(loads) and all(hpa["spec"] == SCALER for hpa in loads)
        and any(cpu_utilization(hpa) is not None for hpa in loads),
        "continuous_snapshots": bool(states) and not any("error" in state for state in states),
        "backlog_verified": bool(boot) and all(log["listen_backlog"] == 256 and log["kernel_somaxconn"] >= 256 for log in boot),
        "p99_dispatch_lag_at_most_50ms": lag <= 0.050,
    }
    warm = [row for row in rows if row["phase"] == "warm"]
    burst = [row for row in rows if row["phase"] == "burst"]
    summary = {
        "checks": checks, "dispatch_p99_s": lag, "warm_success": sum(row["status"] == 200 for row in warm),
        "warm_offered": len(warm), "warm_on_time": harness.on_time(warm),
        "burst_on_time": harness.on_time(burst), "recorded_status": dict(Counter(str(row["status"]) for row in burst)),
        "peak_hpa_desired": max((item.get("status", {}).get("desiredReplicas", 0) for item in loads), default=0),
    }
    harness.save(path / "validation.json", summary)
    if not all(checks.values()):
        raise RuntimeError(f"{path.name}: instrumentation check failed: {checks}")
    print(f"{path.name}: verified; warm on-time {summary['warm_on_time']:.1%}; "
          f"burst on-time {summary['burst_on_time']:.1%}; peak HPA desired {summary['peak_hpa_desired']}", flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    previous = PAIRED / "runs" / "02"
    scripted = json.loads((previous / "protocol.json").read_text())
    base_env = json.loads((previous / "environment.json").read_text())
    hashes = {name: sha256((PAIRED / name).read_bytes()).hexdigest() for name in ("run.py", "workload.py")}
    if hashes != base_env["sha256"]:
        raise RuntimeError("Paired harness differs from the archived scripted experiment")
    trace = [["warm", scripted["warm_seconds"], 10], ["burst", scripted["burst_seconds"], scripted["burst_rate"]],
             ["cool", 5, 10]]
    args.output.mkdir(parents=True)
    harness.save(args.output / "protocol.json", {
        "schedule": scripted["schedule"], "source_order": "paired/runs/02/protocol.json",
        "phases": trace, "deadline_s": scripted["deadline_s"], "hpa_spec": SCALER,
        "primary_window_s": [0, scripted["burst_seconds"]], "fixed_comparison_window_s": [15, 45],
        "recovery": {"window_s": 5, "required_on_time_share": 0.95, "consecutive_windows": 2},
        "warm_up_criterion": "report all outcomes, even warm failures, non-scaling or censored recovery",
    })
    namespace = f"hpa-pairs-{int(time.time())}"
    harness.setup(namespace)
    # The reused load process uses no scale patch and does not need its former role binding.
    harness.kubectl(namespace, "delete", "rolebinding/scale-work")
    metrics = harness.read_json("kube-system", "get", "deployment/metrics-server")
    metrics_args = metrics["spec"]["template"]["spec"]["containers"][0]["args"]
    if "--metric-resolution=15s" not in metrics_args:
        raise RuntimeError(f"Metrics Server does not match the original HPA pilot's 15s setting: {metrics_args}")
    limits = json.loads(subprocess.check_output(
        ["docker", "inspect", harness.CONTEXT, "--format",
         '{"nano_cpus":{{.HostConfig.NanoCpus}},"memory_bytes":{{.HostConfig.Memory}}}'], text=True))
    if limits != base_env["node_limits"]:
        raise RuntimeError(f"Node limits changed from the scripted pairs: {limits}")
    harness.save(args.output / "environment.json", {
        "context": harness.CONTEXT, "namespace": namespace, "image": harness.IMAGE,
        "node_limits": limits, "nodes": harness.read_json(namespace, "get", "nodes"),
        "kubernetes": harness.read_json(namespace, "version"),
        "metrics_server_args": metrics_args, "harness_sha256": hashes,
        "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
    })
    for entry in scripted["schedule"]:
        trial(namespace, args.output, entry, trace)
    print("All six CPU HPA trials completed and passed the instrumentation checks.", flush=True)


if __name__ == "__main__":
    main()
