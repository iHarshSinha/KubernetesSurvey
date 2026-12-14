"""Run scheduled pairs for the frozen off-node scripted study."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import smoke_offnode as smoke


def read(path):
    return json.loads(path.read_text())


def write(path, content):
    path.write_text(json.dumps(content, indent=2) + "\n")


def load_frozen(schedule_path):
    manifest = schedule_path.with_suffix(".sha256")
    if not manifest.exists():
        manifest = schedule_path.with_name("offnode-study-v1.sha256")
    for line in manifest.read_text().splitlines():
        expected, name = line.split("  ", 1)
        if sha256(schedule_path.with_name(name).read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"Frozen input has changed: {name}")
    return read(schedule_path)


def kubectl(*args):
    return subprocess.run(["kubectl", "--context", smoke.CONTEXT, *args], check=True, text=True,
                          capture_output=True, timeout=80).stdout


def cleanup(run):
    if not (run / "config.json").exists():
        return
    namespace = read(run / "config.json")["namespace"]
    if not namespace.startswith("offnode-pair-"):
        raise RuntimeError(f"Refusing to clean up unexpected namespace {namespace}.")
    if kubectl("-n", namespace, "get", "deployment/work", "--ignore-not-found", "-o", "name").strip():
        kubectl("-n", namespace, "scale", "deployment/work", "--replicas=0")
        kubectl("-n", namespace, "wait", "--for=delete", "pod", "-l", "app=paired-work", "--timeout=60s")
    kubectl("-n", namespace, "delete", "pod/load", "--ignore-not-found", "--grace-period=2", "--timeout=60s")


def late_counts(run, window, deadline):
    raw = read(run / "requests.json")
    validation = read(run / "validation.json")
    phase = raw["phases"]["burst"]
    onset = phase["start"]
    low, high = (onset + edge for edge in window)
    cohort = [row for row in raw["requests"] if row["phase"] == "burst" and low <= row["scheduled"] < high]
    if len(cohort) != (window[1] - window[0]) * phase["rps"] or not all(validation["checks"].values()):
        raise RuntimeError("Invalid arrival window or failed trial checks.")
    initial = set(validation["initial_ready_endpoints"])
    replies = [row["finished"] - onset for row in raw["requests"] if row["phase"] == "burst"
               and row["status"] == 200 and row["pod"] and row["pod"] not in initial]
    return {
        "offered": len(cohort),
        "on_time": sum(r["status"] == 200 and r["finished"] - r["scheduled"] <= deadline for r in cohort),
        "first_new_reply_burst_s": min(replies, default=None),
        "scale_sent_burst_s": raw["scale"]["sent"] - onset,
        "dispatch_p99_ms": validation["dispatch_p99_ms"],
        "observations": validation["observations"],
    }


def run_trial(root, delay, rate):
    run = root / f"{delay}s"
    command = [
        sys.executable, str(Path(smoke.__file__)), "--instrument", "--main-study",
        "--paired-delay", str(delay), "--rate", str(rate), str(run),
    ]
    log = root / f"{delay}s.log"
    with log.open("w") as stream:
        result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT)
    try:
        cleanup(run)
    except Exception as error:
        raise RuntimeError(f"Could not stop experimental resources in {run}: {error}") from error
    return run if result.returncode == 0 else None


def run_pair(output, entry, schedule):
    directory = output / f"pair-{entry['pair']:02}"
    directory.mkdir(exist_ok=True)
    trace = schedule["standard_trace"]
    window = schedule["scripted"]["primary_window_s"]
    rate = next(phase[2] for phase in trace["phases"] if phase[0] == "burst")
    for attempt in (1, 2):
        attempt_dir = directory / f"attempt-{attempt:02}"
        attempt_dir.mkdir()
        results = {}
        for gate in entry["readiness_order_s"]:
            print(f"Pair {entry['pair']} attempt {attempt}: running {gate}-second gate", flush=True)
            run = run_trial(attempt_dir, gate, rate)
            if run is None:
                tail = (attempt_dir / f"{gate}s.log").read_text().splitlines()[-12:]
                write(attempt_dir / "retry.json", {"failing_gate_s": gate, "runner_tail": tail})
                print(f"Pair {entry['pair']} attempt {attempt} failed technical checks: {tail[-1] if tail else ''}",
                      flush=True)
                break
            results[str(gate)] = late_counts(run, window, trace["deadline_s"])
            print(f"Pair {entry['pair']}, {gate}s: {results[str(gate)]['on_time']}/{results[str(gate)]['offered']} on time",
                  flush=True)
        if len(results) == 2:
            summary = {
                "pair": entry["pair"], "accepted_attempt": attempt, "gate_order_s": entry["readiness_order_s"],
                "window_burst_s": window, "trials": results,
                "normal_minus_delayed_pp": 100 * (results["0"]["on_time"] - results["20"]["on_time"]) / results["0"]["offered"],
            }
            write(directory / "summary.json", summary)
            return summary
    raise RuntimeError(f"Pair {entry['pair']} failed both technical attempts; diagnose before continuing.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("schedule", type=Path)
    parser.add_argument("pairs", nargs="+", type=int)
    args = parser.parse_args()
    study = load_frozen(args.schedule)
    by_pair = {row["pair"]: row for row in study["scripted"]["schedule"]}
    if args.pairs != sorted(set(args.pairs)) or any(number not in by_pair for number in args.pairs):
        parser.error("Specify distinct scheduled pair numbers in ascending order.")
    deployments = json.loads(kubectl("get", "deployment", "-A", "-o", "json"))["items"]
    if any((d["metadata"]["name"] == "metrics-server"
            or (d["metadata"]["namespace"].startswith("offnode-") and d["metadata"]["name"] == "work"))
           and d["spec"]["replicas"] for d in deployments):
        raise RuntimeError("Stop Metrics Server and any earlier workload on the isolated scripted profile first.")
    args.output.mkdir(parents=True)
    write(args.output / "batch.json", {
        "pairs": args.pairs, "frozen_schedule_sha256": sha256(args.schedule.read_bytes()).hexdigest(),
        "context": smoke.CONTEXT, "node_objects": json.loads(kubectl("get", "nodes", "-o", "json"))["items"],
        "workload_image": smoke.paired.IMAGE,
        "source_sha256": {name: sha256(Path(path).read_bytes()).hexdigest()
                          for name, path in {"runner": __file__, "smoke": smoke.__file__,
                                             "workload": Path(smoke.paired.__file__).with_name("workload.py"),
                                             "diagnostics": Path(smoke.__file__).with_name("diagnostic_workload.py")}.items()},
        "metrics_server": "disabled",
    })
    results = [run_pair(args.output, by_pair[number], study) for number in args.pairs]
    write(args.output / "summary.json", results)


if __name__ == "__main__":
    main()
