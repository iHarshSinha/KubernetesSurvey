# Main study, scripted batch 2

Pairs 3 and 4 from the [frozen protocol](../offnode-study-v1-protocol.md) and [randomized schedule](../offnode-study-v1-schedule.json). Pair 3 ran the 20-second readiness gate first. Pair 4 ran normal readiness first. Each trial scheduled a 75-second burst at 40 requests/s and requested four replicas from two at burst second 15. The load generator and service ran on separate Kubernetes nodes in one Docker Desktop VM. The workload and runner hashes matched the first batch.

The primary window covers burst seconds [45,75) and contains 1,200 offered requests per trial. HTTP 200 must complete within 250 ms of scheduled arrival to count as on time. Gaps are normal minus delayed.

| Pair | Normal on time | Delayed on time | Gap (percentage points) | First successful added-pod reply (burst s, normal / delayed) |
| --- | ---: | ---: | ---: | ---: |
| 3 | 1,166/1,200 (97.17%) | 897/1,200 (74.75%) | 22.42 | 18.67 / 36.70 |
| 4 | 1,173/1,200 (97.75%) | 953/1,200 (79.42%) | 18.33 | 18.70 / 36.67 |

All four trials passed on their first attempt. The largest within-pair difference in scale send time was 6.11 ms and the largest p99 dispatch lag was 6.53 ms. The observer recorded zero initial endpoint absences, workload restarts, and state query errors. The first successful reply from an added pod preceded the primary window in every trial. Four of the twenty planned scripted pairs have now completed.

The [batch records](runs/offnode-study-scripted-batch-02) include the frozen schedule hash, node limits, runner hashes, raw traces, diagnostics, and summaries. Verify the late-window counts from the workspace root:

```sh
python3 experiments/readiness/paired/verify_scripted_batch.py \
  experiments/readiness/paired/runs/offnode-study-scripted-batch-02 \
  experiments/readiness/offnode-study-v1-schedule.json
```

The historical run paths in this note refer to the files inside the [off-node trace archives](../offnode-archives/README.md).
