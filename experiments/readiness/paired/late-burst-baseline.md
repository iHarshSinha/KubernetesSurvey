# Exploratory baseline for late-burst deadline success

Recorded December 14, 2026 from the six retained scripted trials in run 02. The load generator and the synthetic HTTP service shared one Kubernetes node. Each 75-second burst offered 40 requests/s. A scripted request targeted four replicas from an initial two at burst second 15 in both conditions. The conditions used a 0-second or a 20-second readiness gate. HPA was disabled.

## Window and outcome

Count all arrivals scheduled at or after burst second 45 and before second 75. This gives 1,200 offered requests per trial. An arrival counts as on time when the client records HTTP 200 within 250 ms of its scheduled arrival, including client dispatch delay. Slow replies, other status codes, and failures are counted in the denominator. The comparison uses normal minus delayed percentage points, computed from exact counts before rounding.

| Pair | Normal on time | Delayed on time | Gap (percentage points) | First new-pod HTTP 200, normal (burst s) | First new-pod HTTP 200, delayed (burst s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 1,194/1,200 (99.50%) | 966/1,200 (80.50%) | 19.00 | 19.25 | 37.00 |
| 2 | 1,190/1,200 (99.17%) | 1,000/1,200 (83.33%) | 15.83 | 19.00 | 37.02 |
| 3 | 1,199/1,200 (99.92%) | 923/1,200 (76.92%) | 23.00 | 18.95 | 37.02 |

The median paired gap was **19.0 percentage points**, equivalent to 228 fewer on-time requests out of 1,200 in the median pair. The within-condition ranges were **99.2–99.9%** with normal readiness and **76.9–83.3%** with delayed readiness, rounded to one decimal place. Every trial had already recorded a successful reply from an added pod before this window began.

## Evidence and reproduction

Use the [pinned run directory at commit 30b553e](https://github.com/iHarshSinha/KubernetesSurvey/tree/30b553e02aed8401ccccf3fd02db293e53d171e3/experiments/readiness/paired/runs/02). The table was recalculated independently from each trial's `requests.json` and `config.json`, using the initial pod IDs from the configuration to identify the first completed HTTP 200 from an added pod. The six trial logs, six configurations, protocol, and summary matched the pinned commit byte for byte and passed the local SHA-256 manifest check. The recalculated shares and reply times matched the archived summary.

From the supplement checkout, run the existing analyzer to rebuild the summary from its trial inputs:

```sh
python3 experiments/readiness/paired/analyze.py experiments/readiness/paired/runs/02
```

In its output, each trial's `late_on_time` is the fraction of the 1,200 arrivals meeting the deadline in this window. Multiply by 1,200 and round to the nearest integer for the exact numerator. The first new-pod reply is the minimum recorded `new_pods[].first_reply_s` for that trial.

## Limits

This is an exploratory comparison on three existing pairs. The original protocol's primary scripted window was burst seconds 15 to 45. The late-burst window is a separate outcome. These records establish a gap after the first successful reply from added capacity. Queueing, CPU throttling, and connection handling remain hypotheses for the follow-up.

The historical run paths in this note refer to the files inside the [off-node trace archives](../offnode-archives/README.md).
