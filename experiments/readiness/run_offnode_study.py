"""Continue the frozen scripted and HPA pairs without interactive prompts."""

import argparse
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import random
from statistics import median
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
PAIRED = ROOT / "paired"
HPA = ROOT / "hpa-paired"
STORE = ROOT / "offnode-unattended"
SCHEDULE = ROOT / "offnode-study-v1-schedule.json"
CONTEXT = "hpa-readiness-offnode"


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    candidate = path.with_suffix(".tmp")
    candidate.write_text(json.dumps(value, indent=2) + "\n")
    candidate.replace(path)


def command(argv):
    return subprocess.run(argv, capture_output=True, text=True, check=True, timeout=240).stdout


def kubectl(*args):
    return command(["kubectl", "--context", CONTEXT, *args])


def verify_frozen():
    for line in SCHEDULE.with_name("offnode-study-v1.sha256").read_text().splitlines():
        expected, name = line.split("  ", 1)
        if sha256(SCHEDULE.with_name(name).read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"Frozen study input changed: {name}")


def completed(mode, study):
    planned = {row["pair"]: row for row in study[mode]["schedule"]}
    digest = sha256(SCHEDULE.read_bytes()).hexdigest()
    summary_paths = list((STORE / "runs").glob(f"{mode}-*/summary.json"))
    if mode == "scripted":
        summary_paths.extend((PAIRED / "runs").glob("offnode-study-scripted-batch-*/summary.json"))
    results = {}
    for path in sorted(summary_paths):
        data = read(path)
        meta = read(path.with_name("batch.json"))
        if meta.get("frozen_schedule_sha256", meta.get("schedule_sha256")) != digest:
            raise RuntimeError(f"Saved batch used a different schedule: {path.parent}")
        for entry in data if isinstance(data, list) else [data]:
            number = entry["pair"]
            expected = planned.get(number)
            if not expected or entry["gate_order_s"] != expected["readiness_order_s"]:
                raise RuntimeError(f"Pair does not match the frozen schedule: {path}")
            if mode == "hpa" and entry["phase"] != expected["phase"]:
                raise RuntimeError(f"HPA phase assignment differs from schedule: {path}")
            if number in results:
                raise RuntimeError(f"Duplicate accepted {mode} pair {number}; inspect both archives.")
            results[number] = {**entry, "archive": str(path.parent.relative_to(ROOT))}
    return results


def clear_old_load_pods():
    namespaces = set()
    for root in (PAIRED / "runs", HPA / "runs", STORE / "runs"):
        for path in root.rglob("config.json"):
            config = read(path)
            namespace = config.get("namespace", "")
            if namespace.startswith("offnode-"):
                namespaces.add(namespace)
    live = json.loads(kubectl("get", "pods", "-A", "--field-selector", "metadata.name=load", "-o", "json"))
    for pod in live["items"]:
        namespace = pod["metadata"]["namespace"]
        if namespace in namespaces:
            kubectl("-n", namespace, "delete", "pod/load", "--ignore-not-found", "--grace-period=2", "--timeout=60s")


def check_cluster():
    nodes = [CONTEXT, f"{CONTEXT}-m02"]
    kubectl("wait", "--for=condition=Ready", *(f"node/{n}" for n in nodes), "--timeout=40s")
    details = json.loads(command(["docker", "inspect", *nodes]))
    limits = {row["Name"].lstrip("/"): {
        "nano_cpus": row["HostConfig"]["NanoCpus"], "memory_bytes": row["HostConfig"]["Memory"],
    } for row in details}
    if set(limits) != set(nodes) or any(row != {"nano_cpus": 4_000_000_000, "memory_bytes": 3 * 1024**3}
                                        for row in limits.values()):
        raise RuntimeError(f"Docker node limits differ from the frozen study: {limits}")
    deployments = json.loads(kubectl("get", "deployments", "-A", "-o", "json"))["items"]
    if any(row["metadata"]["namespace"].startswith("offnode-") and row["metadata"]["name"] == "work"
           and row["spec"]["replicas"] for row in deployments):
        raise RuntimeError("An earlier experiment workload is still running; inspect it before continuing.")
    return limits


def metrics_for(mode):
    deployment = ["-n", "kube-system", "get", "deployment/metrics-server", "--ignore-not-found", "-o", "json"]
    active = kubectl(*deployment)
    if mode == "scripted":
        if active:
            command(["minikube", "-p", CONTEXT, "addons", "disable", "metrics-server"])
            kubectl("-n", "kube-system", "wait", "--for=delete", "deployment/metrics-server", "--timeout=90s")
        return
    if not active:
        command(["minikube", "-p", CONTEXT, "addons", "enable", "metrics-server"])
        active = kubectl(*deployment)
    containers = json.loads(active)["spec"]["template"]["spec"]["containers"]
    index, container = next((i, c) for i, c in enumerate(containers) if c["name"] == "metrics-server")
    existing = container["args"]
    args = [a for a in existing if not a.startswith("--metric-resolution=")] + ["--metric-resolution=15s"]
    if existing != args:
        patch = [{"op": "add", "path": f"/spec/template/spec/containers/{index}/args", "value": args}]
        kubectl("-n", "kube-system", "patch", "deployment/metrics-server", "--type=json", "-p", json.dumps(patch))
    kubectl("-n", "kube-system", "rollout", "status", "deployment/metrics-server", "--timeout=180s")
    kubectl("wait", "--for=condition=Available", "apiservice/v1beta1.metrics.k8s.io", "--timeout=120s")


def interval(rows, bootstrap, key, stratified):
    values = [row[key] for row in rows]
    out = {"pairs": len(values), "median_pp": median(values) if values else None,
           "paired_differences_pp": values}
    if len(values) < 2:
        return out
    groups = ([row[key] for row in rows if row["phase"] == phase] for phase in ("early", "late")) if stratified else [values]
    groups = [group for group in groups if group]
    rng = random.Random(bootstrap["seed"])
    medians = sorted(median([value for group in groups for value in rng.choices(group, k=len(group))])
                     for _ in range(bootstrap["draws"]))

    def percentile(percent):
        i = percent / 100 * (len(medians) - 1)
        low, high = int(i), min(int(i) + 1, len(medians) - 1)
        return medians[low] + (i - low) * (medians[high] - medians[low])

    out["percentile_95_ci_pp"] = [percentile(p) for p in bootstrap["interval_percentiles"]]
    return out


def summarize(study, results):
    out = {}
    for mode, rows in results.items():
        items = [rows[i] for i in sorted(rows)]
        expected = len(study[mode]["schedule"])
        out[mode] = {"completed": len(items), "planned": expected, "pairs": items}
        if len(items) == expected:
            primary = interval(items, study["bootstrap"], "normal_minus_delayed_pp", mode == "hpa")
            out[mode]["primary"] = primary
            if mode == "hpa":
                after = [r for r in items if r["action_relative_gap_pp"] is not None]
                matched = [r for r in items if r["both_in_assigned_phase"]]
                out[mode]["action_aligned"] = interval(after, study["bootstrap"], "action_relative_gap_pp", True)
                out[mode]["phase_matched"] = interval(matched, study["bootstrap"], "normal_minus_delayed_pp", True)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", action="store_true", help="Read saved status without querying Kubernetes.")
    parser.add_argument("--mode", choices=("scripted", "hpa", "both"), default="both")
    args = parser.parse_args()
    verify_frozen()
    study = read(SCHEDULE)
    modes = ("scripted", "hpa") if args.mode == "both" else (args.mode,)
    if args.status:
        path = STORE / "status.json"
        print(path.read_text() if path.exists() else "No unattended job has started.")
        return

    STORE.mkdir(exist_ok=True)
    (STORE / "runs").mkdir(exist_ok=True)
    status_file = STORE / "status.json"
    with (STORE / "runner.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        all_results = {mode: completed(mode, study) for mode in ("scripted", "hpa")}
        status = {"pid": os.getpid(), "state": "starting", "modes": modes,
                  "completed": {mode: len(rows) for mode, rows in all_results.items()}}
        write(status_file, status)
        try:
            node_limits = check_cluster()
            clear_old_load_pods()
            for mode in modes:
                missing = [row["pair"] for row in study[mode]["schedule"] if row["pair"] not in all_results[mode]]
                if not missing:
                    continue
                metrics_for(mode)
                for number in missing:
                    destination = STORE / "runs" / f"{mode}-{number:02}-{time.time_ns()}"
                    script = PAIRED / "scripted_batch.py" if mode == "scripted" else HPA / "main_hpa_pair.py"
                    status.update(state="running", mode=mode, pair=number,
                                  archive=str(destination.relative_to(ROOT)))
                    write(status_file, status)
                    print(f"{mode} pair {number}: {destination}", flush=True)
                    subprocess.run([sys.executable, "-u", str(script), str(destination), str(SCHEDULE), str(number)],
                                   check=True)
                    if mode == "scripted":
                        subprocess.run([sys.executable, str(PAIRED / "verify_scripted_batch.py"),
                                        str(destination), str(SCHEDULE)], check=True)
                    write(destination / "docker-node-limits.json", node_limits)
                    all_results[mode] = completed(mode, study)
                    status["completed"][mode] = len(all_results[mode])
                    write(status_file, status)
                    write(STORE / "study-summary.json", summarize(study, all_results))
            write(STORE / "study-summary.json", summarize(study, all_results))
            status.update(state="completed", mode=None, pair=None)
            write(status_file, status)
        except BaseException as error:
            status.update(state="stopped", error=str(error))
            write(status_file, status)
            raise


if __name__ == "__main__":
    main()
