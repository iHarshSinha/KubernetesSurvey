# Starting-pod CPU quota intervention

This is one exploratory pair in the same [off-node setup](offnode-smoke.md). Both trials use the 20-second readiness gate and the 40 requests/s, 75-second burst. Each starts with two ready pods and requests four replicas at burst second 15. At second 45 the client sends the Kubernetes Pod resize PATCH to the two starting pods. In the control arm the PATCH requests the existing 350 mCPU hard limit. In the intervention arm it requests 700 mCPU. CPU requests remain 250 mCPU, and newly added work containers and the health containers keep their original resources. The two request calls use the same Kubernetes API path and scheduled time in both arms.

Before the pair, a disposable pod on the worker was resized from 350 to 700 mCPU. Its effective cgroup v2 `cpu.max` changed from `35000 100000` to `70000 100000` with the same pod UID, CPU request and restart count. The trial validation checks the scheduled PATCH times and targets, the acknowledged resource values, the effective quota samples, stable initial Service endpoint membership, and the absence of observed workload restarts.

The post-action comparison uses burst seconds [50,75), allowing five seconds after the scheduled resize. The [45,75) window matches the prior late-burst comparison, and [15,45) provides pre-intervention context. The client deadline is 250 ms from scheduled arrival, and every offered request in the window enters the denominator. Approximate kernel counter windows use wall timestamps; each reported counter delta spans the first and last recorded sample in the window.

The quota increase was scheduled only after capacity had been added. A larger difference after the patch is consistent with a quota contribution if the traces show the effective change and shorter queues or handler times. This diagnostic pair does not estimate how much of the original readiness effect is explained by CPU quota across repeated runs.

## Results

The 700 mCPU condition ran first, followed by the control. The control and intervention sent their scale requests at seconds 15.006 and 15.012; the first successful reply from an added pod arrived at seconds 36.672 and 36.697. Both sent the starting-pod resize requests just after second 45. The two raised limits first appeared in cgroup samples at approximately seconds 45.09 and 46.12. All four pods retained their UIDs from their first applicable observation, and the resize validation and raw state checks found no restarts. The two added pods stayed at 350 mCPU throughout.

| Scheduled burst arrivals | Control, 350 mCPU | Raised quota, 700 mCPU | Raised minus control (percentage points) |
| --- | ---: | ---: | ---: |
| 15–45 s, before patch | 163/1,200 (13.58%) | 161/1,200 (13.42%) | -0.17 |
| 45–75 s, from patch target | 851/1,200 (70.92%) | 1,145/1,200 (95.42%) | +24.50 |
| 50–75 s, with application buffer | 766/1,000 (76.60%) | 1,000/1,000 (100.00%) | +23.40 |

Over seconds 50–75, the starting pods' p95 elapsed handler time was 2,596 ms in the control and 20.14 ms in the raised-quota trial. The starting pods' maximum sampled accept-queue depths were 58 and 34 in the control and 0 in both pods in the raised-quota trial. Their throttled-period deltas were 182 of 226 and 116 of 229 in the control, and 1 of 226 and 0 of 223 with the increased quota, across the samples observed inside this window.

The near-matched pre-patch deadline counts, measured quota change, and improvements in deadline success and queue indicators support **CPU quota as a contributor to slow recovery in this setup**. This one pair has no estimate of between-trial variability. A reversed-order or randomized repeated intervention is needed to estimate the improvement beyond this pair.

[Saved evidence](runs/offnode-quota-pair-01) includes the preflight check, protocol, request logs, state samples, handler and kernel diagnostics, and generated summary. To rebuild the comparison:

```sh
python3 experiments/readiness/paired/analyze_quota_pair.py experiments/readiness/paired/runs/offnode-quota-pair-01
```

The historical run paths in this note refer to the files inside the [off-node trace archives](../offnode-archives/README.md).
