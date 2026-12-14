# Main study, scripted batch 1

Pairs 1 and 2 from the [frozen protocol](../offnode-study-v1-protocol.md) and [randomized schedule](../offnode-study-v1-schedule.json). For both pairs the 20-second readiness gate ran first, followed by the zero-second gate. Each trial used 40 requests/s for 75 seconds, with a scripted request for two to four replicas at burst second 15. The instrumented client and service ran on separate Kubernetes nodes in the same Docker Desktop VM. Metrics Server was disabled for this block.

The primary cohort contains all arrivals scheduled in burst seconds [45,75), with 1,200 offered requests per trial. A request meets its deadline if the client records HTTP 200 within 250 ms of its scheduled arrival. Counts below use the retained runs, and each difference is normal minus delayed.

| Pair | Normal on time | Delayed on time | Gap (percentage points) | First successful added-pod reply (burst s, normal / delayed) |
| --- | ---: | ---: | ---: | ---: |
| 1 | 1,192/1,200 (99.33%) | 929/1,200 (77.42%) | 21.92 | 18.70 / 36.75 |
| 2 | 1,192/1,200 (99.33%) | 893/1,200 (74.42%) | 24.92 | 18.70 / 36.77 |

All four trials passed their technical checks on the first attempt. The largest within-pair difference in scale send time was 3.05 ms, and the largest p99 dispatch lag was 6.09 ms. The observer recorded no initial endpoint absences, workload restarts, or state query errors in these trials. The first successful added-pod reply preceded the primary window in all four trials. The median of these two observed gaps is 23.42 percentage points. This batch is the first two of the planned twenty pairs, so it has no study confidence interval.

The [batch records](runs/offnode-study-scripted-batch-01) include the frozen schedule hash, both node limits, runner source hashes, per-trial input and request traces, diagnostic and state logs, and the per-pair summaries.

Verify the archived counts from the workspace root:

```sh
python3 experiments/readiness/paired/verify_scripted_batch.py \
  experiments/readiness/paired/runs/offnode-study-scripted-batch-01 \
  experiments/readiness/offnode-study-v1-schedule.json
```

The historical run paths in this note refer to the files inside the [off-node trace archives](../offnode-archives/README.md).
