"""Calibrate fixed replica counts, then run three randomized scale-out pairs."""

import argparse
import hashlib
import json
from pathlib import Path
import random
import subprocess
import threading
import time

CONTEXT = "hpa-readiness"
IMAGE = "python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
SOURCE = Path(__file__).with_name("workload.py").read_text()
SCALE_AT = 15
WARM_RATE = 10
WARM_SECONDS = 20
BURST_SECONDS = 75
DEADLINE = 0.250
SEED = 18107


def kubectl(namespace, *command, input=None, timeout=30):
    result = subprocess.run(
        ["kubectl", "--context", CONTEXT, "-n", namespace, *command],
        input=input, capture_output=True, text=True, timeout=timeout,
    )
    if result.returncode:
        raise RuntimeError(f"{' '.join(command[:3])}: {result.stderr.strip()}")
    return result.stdout


def resource(api, kind, name, **body):
    return {"apiVersion": api, "kind": kind, "metadata": {"name": name}, **body}


def apply(namespace, *resources):
    kubectl(namespace, "apply", "-f", "-", input=json.dumps({
        "apiVersion": "v1", "kind": "List", "items": resources,
    }))


def read_json(namespace, *command):
    return json.loads(kubectl(namespace, *command, "-o", "json"))


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def container(name, command, cpu, memory, **extra):
    return {
        "name": name, "image": IMAGE, "imagePullPolicy": "IfNotPresent",
        "command": command, "volumeMounts": [{"name": "code", "mountPath": "/code"}],
        "resources": {"requests": {"cpu": cpu[0], "memory": memory[0]},
                      "limits": {"cpu": cpu[1], "memory": memory[1]}},
        **extra,
    }


def setup(namespace):
    kubectl(namespace, "create", "namespace", namespace)
    rule = {"apiGroups": ["apps"], "resources": ["deployments/scale"],
            "resourceNames": ["work"], "verbs": ["patch"]}
    apply(namespace,
          resource("v1", "ConfigMap", "workload", immutable=True, data={"workload.py": SOURCE}),
          resource("v1", "Service", "work", spec={"selector": {"app": "paired-work"}, "ports": [{"port": 8080}]}),
          resource("v1", "ServiceAccount", "load"),
          resource("rbac.authorization.k8s.io/v1", "Role", "scale-work", rules=[rule]),
          resource("rbac.authorization.k8s.io/v1", "RoleBinding", "scale-work",
                   roleRef={"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "scale-work"},
                   subjects=[{"kind": "ServiceAccount", "name": "load", "namespace": namespace}]),
          resource("v1", "Pod", "load", spec={
              "serviceAccountName": "load", "restartPolicy": "Never",
              "volumes": [{"name": "code", "configMap": {"name": "workload"}}],
              "containers": [container("load", ["sleep", "86400"], ("300m", "1"), ("64Mi", "512Mi"))],
          }))
    kubectl(namespace, "wait", "--for=condition=Ready", "pod/load", "--timeout=180s", timeout=190)


def deploy(namespace, delay, replicas):
    kubectl(namespace, "delete", "deployment/work", "--ignore-not-found",
            "--cascade=foreground", "--timeout=60s", timeout=70)
    work = container("work", ["python", "/code/workload.py", "work"], ("250m", "350m"), ("32Mi", "128Mi"))
    health = container("health", ["python", "/code/workload.py", "health"], ("25m", "100m"), ("16Mi", "64Mi"),
                       env=[{"name": "READINESS_DELAY", "value": str(delay)}],
                       readinessProbe={"httpGet": {"path": "/ready", "port": 8081}, "periodSeconds": 1,
                                       "timeoutSeconds": 2, "failureThreshold": 3})
    for app_container in (work, health):
        app_container["volumeMounts"].append({"name": "state", "mountPath": "/state"})
    labels = {"app": "paired-work"}
    apply(namespace, resource("apps/v1", "Deployment", "work", spec={
        "replicas": replicas, "selector": {"matchLabels": labels},
        "template": {"metadata": {"labels": labels}, "spec": {
            "automountServiceAccountToken": False, "terminationGracePeriodSeconds": 2,
            "volumes": [{"name": "code", "configMap": {"name": "workload"}}, {"name": "state", "emptyDir": {}}],
            "containers": [work, health],
        }},
    }))
    kubectl(namespace, "rollout", "status", "deployment/work", "--timeout=120s", timeout=130)
    initial = {p["metadata"]["name"] for p in read_json(namespace, "get", "pods", "-l", "app=paired-work")["items"]}
    for _ in range(20):
        endpoints = read_json(namespace, "get", "endpointslices", "-l", "kubernetes.io/service-name=work")["items"]
        ready = {e["targetRef"]["name"] for s in endpoints for e in s["endpoints"] if e["conditions"].get("ready")}
        if len(initial) == replicas and initial == ready:
            return sorted(initial)
        time.sleep(0.25)
    raise RuntimeError("Starting Pod and Ready EndpointSlice sets do not match")


def clock_probe(namespace):
    before = time.time()
    remote = float(kubectl(namespace, "exec", "load", "--", "python", "-c", "import time; print(time.time())"))
    return {"host_before": before, "load_wall": remote, "host_after": time.time()}


def monitor(namespace, output, stop):
    with output.open("w") as stream:
        while not stop.is_set():
            before = time.time()
            try:
                result = read_json(namespace, "get", "deployment,pods,endpointslices,hpa")
            except (RuntimeError, subprocess.TimeoutExpired, ValueError) as error:
                result = {"error": str(error)}
            result.update({"host_before": before, "host_after": time.time()})
            print(json.dumps(result), file=stream, flush=True)
            stop.wait(0.75)


def trial(namespace, root, label, delay, replicas, rate, measured=False):
    path = root / label
    path.mkdir()
    print(f"{label}: preparing {replicas} replicas, {delay}s gate", flush=True)
    initial = deploy(namespace, delay, replicas)
    burst_seconds = BURST_SECONDS if measured else 25
    config = {"phases": [("warm", WARM_SECONDS if measured else 12, WARM_RATE),
                         ("burst", burst_seconds, rate), ("cool", 5, WARM_RATE)],
              "target_replicas": 4 if measured else replicas, "scale_at": SCALE_AT if measured else None}
    save(path / "config.json", {"delay": delay, "initial_pods": initial, "initial_replicas": replicas, **config})
    pre_clock = clock_probe(namespace)
    stop = threading.Event()
    watcher = threading.Thread(target=monitor, args=(namespace, path / "state.jsonl", stop))
    watcher.start()
    print(f"{label}: collecting requests", flush=True)
    try:
        raw = kubectl(namespace, "exec", "load", "--", "python", "/code/workload.py", "load", json.dumps(config),
                      timeout=burst_seconds + 55)
        (path / "requests.json").write_text(raw)
    finally:
        stop.set()
        watcher.join()
    save(path / "clock.json", [pre_clock, clock_probe(namespace)])
    save(path / "events.json", read_json(namespace, "get", "events"))
    pods = read_json(namespace, "get", "pods", "-l", "app=paired-work")["items"]
    logs = {pod["metadata"]["name"]: kubectl(namespace, "logs", pod["metadata"]["name"], "-c", "work")
            for pod in pods}
    save(path / "work-logs.json", logs)
    result = json.loads(raw)
    summary = validate(path, result, config)
    print(f"{label}: warm on-time {summary['warm_on_time']:.1%}; "
          f"burst on-time {summary['burst_on_time']:.1%}; final 15s {summary['tail_on_time']:.1%}", flush=True)
    return summary


def on_time(rows):
    return sum(row["status"] == 200 and row["finished"] - row["scheduled"] <= DEADLINE for row in rows) / len(rows)


def validate(path, result, config):
    rows = result["requests"]
    phases = {label: [r for r in rows if r["phase"] == label] for label, _, _ in config["phases"]}
    states = [json.loads(line) for line in (path / "state.jsonl").read_text().splitlines()]
    errors = sum("error" in state for state in states)
    work_logs = json.loads((path / "work-logs.json").read_text())
    expected_counts = all(len(phases[label]) == seconds * rate for label, seconds, rate in config["phases"])
    dispatch_lag = sorted(r["started"] - r["scheduled"] for r in rows)[(99 * len(rows) - 1) // 100]
    warm = phases["warm"]
    burst = phases["burst"]
    onset = result["phases"]["burst"]["start"]
    tail = [r for r in burst if r["scheduled"] >= onset + result["phases"]["burst"]["seconds"] - 15]
    summary = {"warm_on_time": on_time(warm), "burst_on_time": on_time(burst),
               "tail_on_time": on_time(tail), "warm_success": sum(r["status"] == 200 for r in warm),
               "warm_offered": len(warm), "state_samples": len(states), "state_errors": errors,
               "dispatch_p99_s": dispatch_lag}
    logs = [json.loads(log.splitlines()[0]) for log in work_logs.values() if log]
    scale = result["scale"]
    recorded_spec = {item["spec"]["replicas"] for state in states for item in state.get("items", [])
                     if item["kind"] == "Deployment" and item["metadata"]["name"] == "work"}
    has_hpa = any(item["kind"] == "HorizontalPodAutoscaler"
                  for state in states for item in state.get("items", []))
    restarted = any(app["restartCount"] for state in states for item in state.get("items", [])
                    if item["kind"] == "Pod" and item["metadata"].get("labels", {}).get("app") == "paired-work"
                    for app in item.get("status", {}).get("containerStatuses", []))
    save(path / "validation.json", {**summary, "replica_specs": sorted(recorded_spec), "has_hpa": has_hpa,
                                   "has_restart": restarted, "expected_counts": expected_counts})
    if not expected_counts or errors or not states or has_hpa or dispatch_lag > 0.050:
        raise RuntimeError(f"{path.name}: recording or scheduling validity check failed")
    if summary["warm_success"] != len(warm) or summary["warm_on_time"] < 0.99 or restarted:
        raise RuntimeError(f"{path.name}: warm-up or container stability check failed")
    if not logs or any(log["listen_backlog"] != 256 or log["kernel_somaxconn"] < 256 for log in logs):
        raise RuntimeError(f"{path.name}: could not verify listen backlog")
    if scale is not None:
        if (scale.get("replicas") != config["target_replicas"] or
                scale["sent"] - scale["target"] > 0.25 or scale["received"] - scale["sent"] > 1.0 or
                recorded_spec != {2, 4}):
            raise RuntimeError(f"{path.name}: scale intervention missed protocol: {scale}")
    elif recorded_spec != {config["target_replicas"]}:
        raise RuntimeError(f"{path.name}: calibration replica count changed")
    return summary


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--rate", type=int, default=50)
    args = cli.parse_args()
    args.output.mkdir(parents=True)
    namespace = f"paired-readiness-{int(time.time())}"
    setup(namespace)
    environment = {"namespace": namespace, "image": IMAGE, "context": CONTEXT,
                   "kubernetes": read_json(namespace, "version"),
                   "nodes": read_json(namespace, "get", "nodes"),
                   "node_limits": json.loads(subprocess.check_output(
                       ["docker", "inspect", CONTEXT, "--format",
                        '{"nano_cpus":{{.HostConfig.NanoCpus}},"memory_bytes":{{.HostConfig.Memory}}}'],
                       text=True)),
                   "sha256": {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                              for name in ("run.py", "workload.py")}}
    save(args.output / "environment.json", environment)
    calibration = {n: trial(namespace, args.output, f"cal-{n}", 0, n, args.rate) for n in (2, 4)}
    if not (calibration[2]["tail_on_time"] <= 0.90 and calibration[4]["tail_on_time"] >= 0.95):
        raise RuntimeError(f"Calibration failed the fixed-replica separation checks: {calibration}")
    schedule = []
    rng = random.Random(SEED)
    first_conditions = [0, 0, 20]
    rng.shuffle(first_conditions)
    for index, first in enumerate(first_conditions, 1):
        for delay in (first, 20 - first):
            schedule.append({"pair": index, "delay": delay, "label": f"{index:02d}-{delay:02d}s"})
    save(args.output / "protocol.json", {
        "schedule": schedule, "random_seed": SEED, "scale_at_s": SCALE_AT,
        "initial_replicas": 2, "target_replicas": 4, "warm_seconds": WARM_SECONDS,
        "burst_rate": args.rate, "burst_seconds": BURST_SECONDS, "deadline_s": DEADLINE,
        "primary_window_after_target_s": 30, "calibration": calibration,
    })
    print("Calibration passed. Starting the three measured pairs.", flush=True)
    for entry in schedule:
        trial(namespace, args.output, entry["label"], entry["delay"], 2, args.rate, measured=True)
    print("All six measured trials passed instrumentation checks.", flush=True)


if __name__ == "__main__":
    main()
