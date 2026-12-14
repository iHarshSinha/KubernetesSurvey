# Main study, scripted batch 3

Pairs 5 and 6 from the [frozen protocol](../offnode-study-v1-protocol.md) and [randomized schedule](../offnode-study-v1-schedule.json). Pair 5 ordered the 20-second gate before normal readiness. Pair 6 used the reverse order. Each trial scheduled a 75-second burst at 40 requests/s and requested four replicas from two at burst second 15. The load generator and service ran on separate Kubernetes nodes in one Docker Desktop VM.

All 1,200 arrivals scheduled in burst seconds [45,75) enter the primary denominator. HTTP 200 must complete within 250 ms of scheduled arrival to count as on time. Differences are normal minus delayed.

| Pair | Normal on time | Delayed on time | Gap (percentage points) | First successful added-pod reply (burst s, normal / delayed) |
| --- | ---: | ---: | ---: | ---: |
| 5 | 1,199/1,200 (99.92%) | 885/1,200 (73.75%) | 26.17 | 18.62 / 36.70 |
| 6 | 1,187/1,200 (98.92%) | 947/1,200 (78.92%) | 20.00 | 18.82 / 36.62 |

All four trials passed on their first attempt. The largest within-pair difference in scale send time was 6.81 ms and the largest p99 dispatch lag was 6.24 ms. The observer recorded zero initial endpoint absences, workload restarts, and state query errors. An added pod had replied successfully before the primary window in each trial. This brings scripted progress to six of twenty pairs.

The [batch records](runs/offnode-study-scripted-batch-03) include the frozen schedule and runner hashes, node limits, raw traces, diagnostics and summaries. To verify the late-window counts from the workspace root:

```sh
python3 experiments/readiness/paired/verify_scripted_batch.py \
  experiments/readiness/paired/runs/offnode-study-scripted-batch-03 \
  experiments/readiness/offnode-study-v1-schedule.json
```

The historical run paths in this note refer to the files inside the [off-node trace archives](../offnode-archives/README.md).
