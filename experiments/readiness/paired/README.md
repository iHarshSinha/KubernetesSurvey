# Paired readiness-delay experiment

All six trials completed and passed the instrumentation checks. With HPA absent, both conditions scaled from two to four replicas 15 seconds into each burst. Across the three pairs, a 20-second readiness gate reduced the share of requests served within 250 ms by a median of **54.3 percentage points** during the prespecified 30 seconds after the scale target. The first HTTP 200 from an added pod arrived a median of **18.0 seconds later**, measured relative to the scale request.

## Measured results

The primary window covers burst seconds 15 through 45, with 1,200 offered requests per trial. The full burst has 3,000 offered requests per trial. The percentage-point drops below use normal minus delayed, as in the [paired differences CSV](../../../tables/paired-differences.csv). The archived machine-readable summary preserves its original, labeled sign convention.

| Pair | Normal on time, primary | Delayed on time, primary | Primary drop (normal minus delayed) | Full-burst drop (normal minus delayed) | First new reply later with gate |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 65.0% | 12.4% | 52.6 pp | 28.6 pp | +17.75 s |
| 2 | 70.4% | 13.2% | 57.2 pp | 27.9 pp | +18.03 s |
| 3 | 67.8% | 13.5% | 54.3 pp | 30.8 pp | +18.08 s |

The full-burst median on-time shares were **68.0%** for normal readiness and **38.1%** with the gate. In the final 30 seconds of the burst, the within-condition shares were 99.2%–99.9% for normal readiness and 76.9%–83.3% with the gate.

## Timeline and checks

Kubernetes Pod Ready and first-reply times below are relative to burst onset. The Ready column shows the earliest new pod Ready timestamp. The first reply can come from a different new pod. The [machine-readable summary](runs/02/summary.json) gives the timestamps for each added pod.

| Trial | Scale patch sent | Scale acknowledged | First new Pod Ready | First new HTTP 200 | Full-burst on-time | Full-burst HTTP 200 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 01-00s | 15.011 s | 15.018 s | 18.60 s | 19.25 s | 66.7% | 2,680/3,000 |
| 01-20s | 15.006 s | 15.014 s | 36.25 s | 37.00 s | 38.1% | 1,764/3,000 |
| 02-00s | 15.004 s | 15.013 s | 18.88 s | 19.00 s | 68.5% | 2,617/3,000 |
| 02-20s | 15.004 s | 15.012 s | 36.54 s | 37.02 s | 40.5% | 1,841/3,000 |
| 03-20s | 15.005 s | 15.013 s | 36.15 s | 37.02 s | 37.2% | 1,864/3,000 |
| 03-00s | 15.005 s | 15.015 s | 18.79 s | 18.95 s | 68.0% | 2,648/3,000 |

The largest within-pair difference in scale send timing was 5.1 ms relative to burst onset. The worst trial-level p99 dispatch lag was 11.2 ms. Every trial served all 200 warm-up requests within 250 ms. Each trial added two pods, and both appear in its Ready, EndpointSlice and successful-response records. The archived Deployment specs matched across trials after removing the scale count and readiness delay fields.

The sampled state showed no original pod losing Ready during the measured bursts, and the archived Kubernetes events recorded no warm-up or burst probe failures on the original pods.

The planned gain in capacity and offered traffic were matched between conditions. The consistent paired differences therefore provide local evidence that the imposed readiness gate reduced deadline success after the scale action. The estimate applies to three pairs on one node with one synthetic workload and burst. The experiment held the scale action under external control, so the data do not quantify how HPA itself would respond.

## Method and reproduction

This experiment adapts the project's [original readiness pilot](../results.md). It uses the same synthetic CPU work per request, but changes the server and the intervention. No external experimental data or research artifacts enter the analysis. The workload server configures its 256-entry TCP listen backlog before binding and activation. A health sidecar with a separate CPU budget listens on its own port and reads an atomic marker written when the work socket is listening. Its readiness gate starts from that marker. The Work Service sends traffic to Ready pods. The readiness variants use the same pinned Python image, CPU allocations, request schedule and controller-free scale command.

Each measured trial starts with two Ready pods, warms up at 10 requests/s for 20 seconds, runs a 75-second burst at 40 requests/s, and returns to 10 requests/s for five seconds. The load process sends the same Deployment scale patch 15 seconds into the burst and the API acknowledges four desired replicas. The load process timestamps the patch and every request on the same monotonic clock. The runner separately saves host polling bounds, Kubernetes object timestamps, two coarse clock-offset checks and per-pod startup logs. EndpointSlice observations measure routing eligibility. Successful replies identify traffic that actually reached a new pod. Polling and Kubernetes timestamp resolution limit comparisons across sources.

The [saved protocol](runs/02/protocol.json), written before the measured pairs, specifies the execution order, target and primary 30-second observation window. The outcome uses all requests scheduled in that window. Requests meet the deadline if HTTP 200 arrives within 250 ms of the scheduled time, including dispatch lag. Each pair starts both conditions from fresh deployments. In the randomized order with balanced starting conditions as closely as three pairs allow, normal ran first in two pairs and delayed first in one.

The two pilot calibrations are in [runs/01](runs/01) and [runs/02](runs/02). Calibration required at most 90% on-time with two fixed replicas and at least 95% with four fixed replicas in the final 15 seconds of the calibration burst. At 50 requests/s, the four-replica result was 86.1%, and no measured pairs were run at that rate. At 40 requests/s, the two- and four-replica results were 0.0% and 99.8%. The rate was then fixed before measured data collection. The workload requires 20 ms of thread CPU time per request with limits of 350 mCPU per work container and 100 mCPU per probe sidecar. Measurements ran on the same dedicated single-node Minikube profile using an isolated experiment namespace. The [environment record](runs/02/environment.json) contains the cluster version, image digest and Docker node limits.

The analyzer needs only the saved files. From the project root:

```sh
python3 experiments/readiness/paired/analyze.py experiments/readiness/paired/runs/02
shasum -a 256 -c experiments/readiness/reanalysis/original-files.sha256
```

For cluster setup, preflight, and cleanup, see [Run fresh paired trials](../../../README.md#run-fresh-paired-trials). Launch the 40 requests/s scripted suite from the repository root:

```sh
python3 run_paper.py scripted /tmp/readiness-scripted-repeat
```
