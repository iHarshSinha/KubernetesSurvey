# Local HPA readiness experiment

The [protocol](../pilot-protocol.md) defines the comparison and outcome measures. This directory contains the workload, Kubernetes runner, raw measurements and analysis for the single-node pilot.

- `workload.py` serves the CPU-bound endpoint and generates open-loop load inside the cluster.
- `run.py` creates the app, Service, load pod and CPU-based HPA in the dedicated Minikube context. It records Kubernetes snapshots approximately every two seconds and writes request results after each trial. The workload ConfigMap name includes a hash of its contents, so a rerun cannot silently reuse an old mounted script.
- `analyze.py` validates the burst duration, arrival dispatch, scaling and readiness timestamps and computes request outcomes. `plot.py` plots the median and full range of trial-level windows with Matplotlib.
- `smoke/` holds the two 75-second calibration runs. `trials/` preserves an excluded 75-second run and an interrupted attempt. `measured/` holds the restarted 120-second comparison. Each completed trial includes request observations, Kubernetes snapshots and events. Environment details are in [environment.json](measured/environment.json).

Read the [results report](results.md) for the validated comparison.

The [provenance record](provenance.md) documents the pilot’s origin and the closest work found in a targeted search.

## Repeat locally

Use a dedicated context named `hpa-readiness` with a functioning Metrics Server sampling every 15 seconds. The original cluster used Minikube with Docker, four virtual CPUs and 5 GiB RAM. The runner uses the fixed namespace `hpa-study` and replaces its own Deployment and HPA between trials. Use a fresh output directory to preserve existing measurements.

From the repository root:

```sh
python3 experiments/readiness/run.py experiment experiments/readiness/repeat
python3 experiments/readiness/analyze.py experiments/readiness/repeat experiments/readiness/repeat-summary.json
python3 experiments/readiness/plot.py experiments/readiness/repeat-summary.json experiments/readiness/repeat.png
```

The analysis defaults to a 120-second burst. Pass `--burst-seconds 75` when analyzing the saved smoke data. Workload generation requires the Python image and analysis uses the host Python standard library. Plotting additionally requires Matplotlib.
