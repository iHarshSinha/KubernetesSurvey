"""Run the five frozen scripted delay-sweep blocks and archive each trial."""

import argparse
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import time

from run_offnode_study import (
    PAIRED, ROOT, SCHEDULE, STORE, check_cluster, clear_old_load_pods, metrics_for, read,
    verify_frozen, write,
)

SWEEP = ROOT / "offnode-delay-sweep"
SCHEDULE_HASH = sha256(SCHEDULE.read_bytes()).hexdigest()
RUNNER = PAIRED / "smoke_offnode.py"

# The existing scripted runner keeps the namespace cleanup and late-window rules.
sys.path.insert(0, str(PAIRED))
from scripted_batch import cleanup, late_counts


def archived_blocks(plan):
    scheduled = {row["block"]: row["readiness_order_s"] for row in plan["schedule"]}
    found = {}
    for path in sorted((SWEEP / "runs").glob("block-*/summary.json")):
        row = read(path)
        number = row["block"]
        if (number in found or row["frozen_schedule_sha256"] != SCHEDULE_HASH
                or row["order_s"] != scheduled.get(number)):
            raise RuntimeError(f"Conflicting or off-schedule sweep archive: {path.parent}")
        found[number] = {**row, "archive": str(path.parent.relative_to(ROOT))}
    return found


def check_trial(path, gate, plan, study):
    config = read(path / "config.json")
    required = list(study["standard_trace"]["phases"])
    required[1] = ["burst", plan["burst_s"], required[1][2]]
    if config["readiness_delay_s"] != gate or config["phases"] != required:
        raise RuntimeError("Readiness gate or burst differs from the frozen sweep.")
    return late_counts(path, plan["late_window_s"], study["standard_trace"]["deadline_s"])


def run_trial(directory, gate, plan, study):
    path = directory / f"{gate}s"
    log = directory / f"{gate}s.log"
    rate = study["standard_trace"]["phases"][1][2]
    args = [sys.executable, str(RUNNER), "--instrument", "--main-study", "--paired-delay", str(gate),
            "--burst-seconds", str(plan["burst_s"]), "--rate", str(rate), str(path)]
    with log.open("w") as stream:
        result = subprocess.run(args, stdout=stream, stderr=subprocess.STDOUT, check=False)
    cleanup(path)
    if result.returncode:
        detail = "\n".join(log.read_text().splitlines()[-10:])
        raise RuntimeError(detail or f"Trial returned exit code {result.returncode}.")
    return check_trial(path, gate, plan, study)


def run_block(entry, plan, study, node_limits, update):
    order = entry["readiness_order_s"]
    number = entry["block"]
    directory = SWEEP / "runs" / f"block-{number:02}-{time.time_ns()}"
    directory.mkdir(parents=True)
    write(directory / "environment.json", {
        "node_limits": node_limits,
        "metrics_server": "disabled",
        "frozen_schedule_sha256": SCHEDULE_HASH,
        "runner_sha256": sha256(RUNNER.read_bytes()).hexdigest(),
    })
    for attempt in (1, 2):
        attempt_path = directory / f"attempt-{attempt:02}"
        attempt_path.mkdir()
        trials = {}
        for gate in order:
            update(state="running", block=number, attempt=attempt, gate_s=gate,
                   archive=str(directory.relative_to(ROOT)))
            print(f"Sweep block {number}, attempt {attempt}, gate {gate}s", flush=True)
            try:
                trials[str(gate)] = run_trial(attempt_path, gate, plan, study)
            except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
                write(attempt_path / "retry.json", {"gate_s": gate, "reason": str(error)})
                print(f"Technical failure in block {number}, gate {gate}: {error}", flush=True)
                break
            result = trials[str(gate)]
            print(f"Gate {gate}s: {result['on_time']}/{result['offered']} late-window on time", flush=True)
        if len(trials) == len(order):
            baseline = trials["0"]
            deltas = {
                gate: 100 * (row["on_time"] / row["offered"] - baseline["on_time"] / baseline["offered"])
                for gate, row in trials.items()
            }
            summary = {"block": number, "accepted_attempt": attempt, "order_s": order, "trials": trials,
                       "minus_zero_gate_pp": deltas, "window_burst_s": plan["late_window_s"],
                       "frozen_schedule_sha256": SCHEDULE_HASH}
            write(directory / "summary.json", summary)
            return
        # A cleanup failure can leave a workload running. Stop rather than contaminating the next trial.
        check_cluster()
    raise RuntimeError(f"Sweep block {number} failed two attempts; inspect its saved logs.")


def save_summary(plan, blocks):
    ordered = [row for _, row in sorted(blocks.items())]
    gates = sorted(plan["schedule"][0]["readiness_order_s"])
    lines = {}
    for gate in gates:
        values = [block["trials"][str(gate)] for block in ordered]
        if values:
            lines[str(gate)] = {
                "median_on_time_pct": median(100 * row["on_time"] / row["offered"] for row in values),
                "median_change_from_zero_pp": median(b["minus_zero_gate_pp"][str(gate)] for b in ordered),
                "first_reply_after_late_window_start_count": sum(
                    row["first_new_reply_burst_s"] is None
                    or row["first_new_reply_burst_s"] >= plan["late_window_s"][0]
                    for row in values
                ),
            }
    write(SWEEP / "summary.json", {"completed": len(ordered), "planned": len(plan["schedule"]),
                                   "window_burst_s": plan["late_window_s"], "gates": lines, "blocks": ordered})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()
    status_file = SWEEP / "status.json"
    if args.status:
        print(status_file.read_text() if status_file.exists() else "No sweep job has started.")
        return
    verify_frozen()
    study = read(SCHEDULE)
    main_status = read(STORE / "status.json")
    if any(main_status["completed"][mode] != len(study[mode]["schedule"]) for mode in ("scripted", "hpa")):
        raise RuntimeError("The main pairs must finish before reusing the isolated cluster for the sweep.")
    plan = study["delay_sweep"]
    SWEEP.mkdir(exist_ok=True)
    (SWEEP / "runs").mkdir(exist_ok=True)
    status = {"pid": os.getpid(), "state": "starting", "completed": 0}

    def update(**values):
        status.update(values)
        write(status_file, status)

    with (STORE / "runner.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            blocks = archived_blocks(plan)
            update(completed=len(blocks))
            save_summary(plan, blocks)
            if len(blocks) != len(plan["schedule"]):
                limits = check_cluster()
                clear_old_load_pods()
                metrics_for("scripted")
                for row in plan["schedule"]:
                    if row["block"] in blocks:
                        continue
                    run_block(row, plan, study, limits, update)
                    blocks = archived_blocks(plan)
                    save_summary(plan, blocks)
                    update(completed=len(blocks))
            update(state="completed", block=None, gate_s=None)
        except BaseException as error:
            update(state="stopped", error=str(error))
            raise


if __name__ == "__main__":
    main()
