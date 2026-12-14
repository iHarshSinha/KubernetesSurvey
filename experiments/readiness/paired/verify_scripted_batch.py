"""Independently verify the retained scheduled pairs from their raw records."""

from hashlib import sha256
from pathlib import Path
import json
import sys

def load(path):
    return json.loads(path.read_text())


if len(sys.argv) != 3:
    raise SystemExit("Usage: verify_scripted_batch.py BATCH_DIRECTORY FROZEN_SCHEDULE")
batch, schedule_file = (Path(arg) for arg in sys.argv[1:])
schedule = load(schedule_file)
batch_meta = load(batch / "batch.json")
assert batch_meta["frozen_schedule_sha256"] == sha256(schedule_file.read_bytes()).hexdigest()
assert batch_meta["metrics_server"] == "disabled"
expected = [row for row in schedule["scripted"]["schedule"] if row["pair"] in batch_meta["pairs"]]
summaries = load(batch / "summary.json")
assert len(summaries) == len(expected)
trace = schedule["standard_trace"]
for row, pair in zip(expected, summaries):
    assert row["pair"] == pair["pair"] and row["readiness_order_s"] == pair["gate_order_s"]
    attempt = batch / f"pair-{pair['pair']:02}" / f"attempt-{pair['accepted_attempt']:02}"
    result = {}
    for gate in row["readiness_order_s"]:
        root = attempt / f"{gate}s"
        config, raw, validation = (load(root / name) for name in ("config.json", "requests.json", "validation.json"))
        assert config["readiness_delay_s"] == gate and config["phases"] == trace["phases"]
        assert config["main_study"] and all(validation["checks"].values())
        assert validation["dispatch_p99_ms"] <= trace["dispatch_p99_limit_ms"]
        assert validation["observations"]["state_samples"] > 0
        assert config["workload_sha256"] == batch_meta["source_sha256"]["workload"]
        assert (root/"diagnostic-source.sha256").read_text().strip() == batch_meta["source_sha256"]["diagnostics"]
        assert raw["scale"]["replicas"] == schedule["scripted"]["scale_replicas"]
        burst = sorted((r for r in raw["requests"] if r["phase"] == "burst"), key=lambda r: r["scheduled"])
        origin, rate = (raw["phases"]["burst"][key] for key in ("start", "rps"))
        assert len(burst) == 3000 and rate == 40
        assert all(abs(row["scheduled"]-(origin+i/rate)) < 1e-6 for i,row in enumerate(burst))
        low,high=schedule["scripted"]["primary_window_s"]
        window=burst[low*rate:high*rate]
        result[gate] = sum(r["status"] == 200 and r["finished"]-r["scheduled"] <= trace["deadline_s"] for r in window)
        assert pair["trials"][str(gate)]["on_time"] == result[gate]
        assert pair["trials"][str(gate)]["offered"] == len(window) == 1200
    difference = 100*(result[0]-result[20])/1200
    assert abs(difference-pair["normal_minus_delayed_pp"]) < 1e-6
    print(f"Pair {pair['pair']}: {result[0]}/1200 normal vs {result[20]}/1200 delayed; gap {difference:.2f} pp")
