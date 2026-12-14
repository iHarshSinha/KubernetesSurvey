"""Rebuild the exploratory in-place quota comparison from the two saved trials."""

import argparse
import json
from pathlib import Path

from analyze_diagnostic_pair import analyze_trial, read_json


def quota_trial(path, protocol, limit):
    summary = analyze_trial(path, protocol, protocol["readiness_delay_s"])
    run = read_json(path / "requests.json")
    validation = read_json(path / "validation.json")["quota"]
    config = read_json(path / "config.json")
    onset = run["phases"]["burst"]["start"]
    if config["quota_limit_mcpu"] != limit or validation["requested_mcpu"] != limit:
        raise ValueError(f"{path.name}: unexpected work CPU limit.")
    if set(config["quota_pods"]) != {row["pod"] for row in validation["actions"]}:
        raise ValueError(f"{path.name}: quota target did not match the starting pods.")

    watched = read_json(path / "work-diagnostics.json")
    for pod, lines in watched.items():
        samples = [row for row in map(json.loads, lines.splitlines()) if row["event"] == "sample"]
        observed = {row["cpu_quota_mcpu"] for row in samples}
        expected = {350, limit} if pod in config["quota_pods"] else {350}
        if observed != expected:
            raise ValueError(f"{path.name}: unexpected observed quota on {pod}: {observed}")
    summary["quota_action_sent_burst_s"] = [row["sent"] - onset for row in validation["actions"]]
    summary["quota_kernel_first_sample_burst_s"] = validation["first_new_kernel_quota_burst_s"]
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    root = parser.parse_args().directory
    protocol = read_json(root / "protocol.json")
    control, raised = (quota_trial(root / f"{limit}m", protocol, limit) for limit in (350, 700))
    differences = {
        window: 100 * (raised["windows"][window]["on_time"] - row["on_time"]) / row["offered"]
        for window, row in control["windows"].items()
    }
    print(json.dumps({"control": control, "raised": raised,
                      "raised_minus_control_pp": differences}, indent=2))


if __name__ == "__main__":
    main()
