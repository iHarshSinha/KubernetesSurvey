# Instrumented off-node burst calibration

The load generator and workload ran on separate Kubernetes nodes in the same Docker Desktop VM. Each node had a 4-CPU and 3-GiB Docker limit. Both conditions used the [diagnostic workload](diagnostics.md), normal readiness, and the Kubernetes ClusterIP Service. The two fixed replica counts ran sequentially in separate namespaces. Neither configured a scale action or HPA. The checks used the recorded Deployment spec and ready EndpointSlice entries throughout the run.

## Calibration rule

The original calibration rule requires at most 90% on-time success with two replicas and at least 95% with four replicas. Each run had a 12-second warm-up at 10 requests/s, a 25-second burst, and a 5-second cool-down at 10 requests/s. The test window is burst seconds [10, 25), with 600 offered requests at 40 requests/s. An arrival counts as on time when the client records HTTP 200 within 250 ms of its scheduled arrival, including dispatch delay.

To repeat with the existing two-node profile, run the following commands sequentially using distinct output directories:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 experiments/readiness/paired/smoke_offnode.py --instrument --fixed-replicas 2 --rate 40 /tmp/offnode-cal-2
PYTHONDONTWRITEBYTECODE=1 python3 experiments/readiness/paired/smoke_offnode.py --instrument --fixed-replicas 4 --rate 40 /tmp/offnode-cal-4
```

Stop each temporary work deployment before starting the next run. Use the namespace recorded in its output `config.json`. The recorded runs waited for the first workload pods to terminate before launching the second deployment.

## Results at 40 requests/s

| Fixed replicas | On time in final 15 s | On time over full burst | Dispatch p99 | Valid state samples |
| ---: | ---: | ---: | ---: | ---: |
| 2 | 0 / 600 (0.0%) | 39 / 1,000 (3.9%) | 4.45 ms | 57 |
| 4 | 599 / 600 (99.8%) | 996 / 1,000 (99.6%) | 5.56 ms | 54 |

Both runs passed the calibration rule. The archived request logs reproduce every count in the table, and all 120 warm-up requests in each run met the deadline. All successful HTTP responses joined to a handler in the recorded diagnostics. The observed ready endpoint set stayed fixed at each recorded poll.

Select **40 requests/s** for the first diagnostic pair. Each replica count was run once, and the calibration used fixed deployments with 25-second bursts. These results establish the intended contrast for selecting a rate. The upcoming 75-second paired trial will evaluate behavior during scale-out.

- [Two-replica records](runs/offnode-calibration-40rps-2)
- [Four-replica records](runs/offnode-calibration-40rps-4)

The historical run paths in this note refer to the files inside the [off-node trace archives](../offnode-archives/README.md).
