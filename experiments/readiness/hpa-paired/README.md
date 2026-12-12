# Paired stock CPU HPA experiment

All six runs completed and passed the instrumentation checks. For the 75-second burst, the median on-time share was **32.2%** with normal readiness and **17.8%** with the 20-second gate. The median within-pair drop was **14.1 percentage points** (normal minus delayed), as in the [paired differences CSV](../../../tables/paired-differences.csv). The archived machine-readable summary preserves its original, labeled sign convention.

## On-time success and recovery

A request counts as on time if it receives HTTP 200 within 250 ms of its scheduled arrival. The denominator is all offered requests, including failures and slow responses. The primary metric spans the entire burst, which has 3,000 offered requests per trial. Recovery is the end of the second consecutive five-second burst window in which at least 190 of 200 offered requests met the deadline.

| Pair | Normal full burst | Delayed full burst | Drop (normal minus delayed) | Normal recovery (s) | Delayed recovery (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 32.2% | 18.2% | 14.1 pp | 75.0 | — |
| 2 | 28.8% | 17.8% | 11.0 pp | — | — |
| 3 | 45.0% | 10.7% | 34.3 pp | 60.0 | — |

A dash denotes recovery unobserved within the 75-second burst. A value of 75 means the last two windows met the criterion. The machine-readable summary also includes the fixed 15–45 second comparison window from the scripted experiment. With HPA enabled, that window can include time before the controller's first scale action.

## Capacity timeline

Times are relative to scheduled burst onset. The first HPA increase is the controller's recorded `lastScaleTime` from the first poll whose desired target exceeded two. Pod Ready timestamps come from Kubernetes conditions. Endpoint times use the end of the first query that observed an additional ready endpoint. First new HTTP 200 is the earliest completed burst response identified as coming from a new pod.

| Trial | HPA first scale (s) | First observed desired above two | Highest observed desired | First new Pod Ready (s) | First extra ready endpoint observed (s) | First new HTTP 200 (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 01-00s | 37.1 | 4 | 4 | 41.1 | 41.8 | 41.4 |
| 01-20s | 22.6 | 3 | 4 | 43.6 | 44.3 | 44.4 |
| 02-00s | 38.0 | 4 | 4 | 41.0 | 41.9 | 41.3 |
| 02-20s | 22.6 | 3 | 4 | 43.6 | 44.4 | 44.6 |
| 03-20s | 37.8 | 4 | 4 | 58.8 | 60.1 | 59.7 |
| 03-00s | 23.0 | 3 | 5 | 27.0 | 28.0 | 27.4 |

Normal readiness showed a first HPA increase at 23.0–38.0 seconds from burst onset, and the first successful reply from a new pod arrived 3.3–4.4 seconds after that increase.
The 20-second gate showed a first HPA increase at 22.6–37.8 seconds from burst onset, and the first successful reply from a new pod arrived 21.8–22.0 seconds after that increase.

All six runs completed 200 of 200 warm-up requests within the deadline.
No starting pod was sampled unready and no starting-pod probe failures were logged during the measurement period.
The largest trial-level p99 dispatch lag was 6.6 ms. Request timestamps use the load pod's monotonic clock. Kubernetes object times have one-second resolution, and comparisons with observer times also carry clock and polling uncertainty. The summary preserves query time bounds and the clock checks.

## Method and reproducibility

This is the HPA follow-up to the [scripted paired experiment](../paired/README.md). It reuses the byte-identical request generator, work server and probe sidecar with the same pinned image, Pod specs, resource limits, three-pair execution order and trace. Each run starts with a fresh Deployment, two ready replicas and a fresh HPA. The load generator has no scripted scale action. The 10 requests/s, 20-second warm-up is followed by 40 requests/s for 75 seconds and 10 requests/s for 5 seconds. Stock Kubernetes HPA targets 65% Pod CPU utilization over CPU requests, allows 2–8 replicas, and uses its default scaling behavior. Pod CPU here includes the work server and health sidecar, with a combined CPU request of 275 mCPU. Metrics Server samples at 15-second intervals. Each run waits for the HPA to report usable CPU data with two replicas before starting the trace.

The controller can choose different action times and replica counts. The within-pair outcome estimates therefore describe the readiness conditions with the controller in the loop on this tested workload. The scripted comparison establishes the effect under a fixed scale action and was run separately. There are three pairs on one node and no inference about other workloads.

The archived HPA objects report aggregate utilization, replica counts, conditions, and scale timestamps. The environment file records the Metrics Server resolution. The archive lacks per-pod CPU sample timestamps and values, the effective controller-manager sync settings, and the exact inputs used at each reconciliation. These records establish scale actions and request outcomes. They cannot determine whether sampling timing or the handling of missing and not-yet-ready pod metrics explains the differences across trials. [Kubernetes HPA algorithm](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/#algorithm-details)

Minikube reset Metrics Server to 60 seconds on startup. The runner stopped during preflight before any request measurement at that resolution. The complete run used 15 seconds, matching the original HPA pilot.

The first attempt at pair 3 was archived because the normal trial’s load generator recorded a p99 dispatch lag of 89.6 ms, above the prespecified 50 ms limit. Both conditions were rerun in the same order. The [archived attempt](runs/02/attempt-01-pair03) and [retry record](runs/02/retry.json) preserve the excluded data and reason.

See the [protocol](runs/02/protocol.json), [environment](runs/02/environment.json), and [raw trials and summary](runs/02). The analyzer reads the saved files without running the cluster.

```sh
python3 experiments/readiness/hpa-paired/analyze.py experiments/readiness/hpa-paired/runs/02
```

For a fresh run, see the [cluster setup, preflight, retry, and cleanup instructions](../../../README.md#run-fresh-paired-trials). From the repository root:

```sh
python3 run_paper.py hpa --preflight-only
python3 run_paper.py hpa /tmp/readiness-hpa-repeat
```
