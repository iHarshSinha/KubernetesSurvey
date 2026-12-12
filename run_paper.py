"""Start a fresh paired trial suite with the paper's settings."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

EXPERIMENTS = Path(__file__).resolve().parent / "experiments" / "readiness"
CONTEXT = "hpa-readiness"


def preflight(mode):
    reference_path = EXPERIMENTS / "paired" / "runs" / "02" / "environment.json"
    reference = json.loads(reference_path.read_text())
    limits = json.loads(subprocess.check_output(
        ["docker", "inspect", CONTEXT, "--format",
         '{"nano_cpus":{{.HostConfig.NanoCpus}},"memory_bytes":{{.HostConfig.Memory}}}'],
        text=True, timeout=20,
    ))
    if limits != reference["node_limits"]:
        raise ValueError(f"Docker node limits: expected {reference['node_limits']}, got {limits}")

    kubectl = ["kubectl", "--context", CONTEXT, "--request-timeout=15s"]
    version = json.loads(subprocess.check_output(
        [*kubectl, "get", "--raw=/version"], text=True, timeout=20,
    ))["gitVersion"]
    expected_version = reference["kubernetes"]["serverVersion"]["gitVersion"]
    if version != expected_version:
        raise ValueError(f"Kubernetes: expected {expected_version}, got {version}")

    if mode == "hpa":
        deployment = json.loads(subprocess.check_output(
            [*kubectl, "-n", "kube-system", "get", "deployment/metrics-server", "-o", "json"],
            text=True, timeout=20,
        ))
        containers = deployment["spec"]["template"]["spec"]["containers"]
        metrics = next(container for container in containers if container["name"] == "metrics-server")
        if "--metric-resolution=15s" not in metrics.get("args", []):
            raise ValueError("Metrics Server must use --metric-resolution=15s. See README.md.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("scripted", "hpa"))
    parser.add_argument("output", type=Path, nargs="?", help="unused output directory")
    parser.add_argument("--preflight-only", action="store_true", help="check the dedicated cluster without starting trials")
    args = parser.parse_args()
    if args.output is None and not args.preflight_only:
        parser.error("an output directory is required when starting trials")
    if args.output is not None and args.output.exists():
        parser.error(f"output already exists: {args.output}")
    try:
        preflight(args.mode)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, StopIteration) as error:
        parser.exit(1, f"Preflight failed for {CONTEXT}: {error}\n")

    print(f"Preflight passed for {args.mode} on {CONTEXT}.", flush=True)
    if args.preflight_only:
        return 0
    if args.mode == "scripted":
        runner = EXPERIMENTS / "paired" / "run.py"
        command = [sys.executable, "-u", str(runner), str(args.output), "--rate", "40"]
    else:
        runner = EXPERIMENTS / "hpa-paired" / "run_hpa.py"
        command = [sys.executable, "-u", str(runner), str(args.output)]
    return subprocess.run(command, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
