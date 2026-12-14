# Instrumented off-node readiness-delay pair

The first diagnostic pair used the [calibrated rate](calibration-offnode.md) of 40 requests/s, normal readiness and a 20-second readiness gate. The same instrumented client and work server ran on separate Kubernetes nodes in the existing two-node Minikube profile. The nodes shared one physical host. Each condition began with two ready replicas, used a 20-s warm-up, a 75-s burst, and a 5-s cool-down, and requested four replicas at burst second 15. The configuration and order were recorded in the protocol before launching the trials. HPA was absent.

Compare HTTP 200 completed within 250 ms of scheduled arrival, using all offered requests as the denominator. The principal diagnostic window is [45,75) from scheduled burst onset, with 1,200 requests per trial. The earlier [15,45) window and the full burst provide context. Server durations are calculated on the server's monotonic clock and connected to client records by request ID. The kernel counter windows use wall timestamps to group samples approximately. A cumulative counter delta spans the first and last sample inside each window.

The first successful reply from an added pod is the earliest completed HTTP 200 whose responding pod was outside the two initial ready endpoints. Request attribution for timeout rows uses the diagnostic handler log if an ID match exists. A completed TCP handshake alone does not time kernel queue residence. Thread CPU is measured inside the handler; elapsed handler time also includes waiting and response handling. Accept-queue readings are instantaneous samples.

## Verified outcomes

The delayed run went first. The scale requests were sent at burst seconds 15.0109 with normal readiness and 15.0091 with the delayed gate, a difference of about 1.74 ms. The first new-pod HTTP 200 completed at burst seconds 18.75 and 36.67, respectively. Both trials passed placement, warm-up, dispatch, scale-action, and state checks. All 3,250 request IDs in each run joined to a server handler.

| Scheduled burst arrivals | Normal on time | Delayed on time | Gap (percentage points) |
| --- | ---: | ---: | ---: |
| 0 to 75 s | 1,990/3,000 (66.33%) | 1,106/3,000 (36.87%) | 29.47 |
| 15 to 45 s | 781/1,200 (65.08%) | 144/1,200 (12.00%) | 53.08 |
| 45 to 75 s | 1,173/1,200 (97.75%) | 938/1,200 (78.17%) | 19.58 |

The late gap recurred with the load generator on a separate Kubernetes node. This is one exploratory pair.

## Where the late misses occurred

| Measurement in burst seconds [45,75) | Normal readiness | Delayed readiness |
| --- | ---: | ---: |
| Matched arrivals handled by initial pods that missed the deadline | 18/578 | 248/578 |
| Matched arrivals handled by added pods that missed the deadline | 9/622 | 14/622 |
| Initial-pod handler elapsed p95 | 201.1 ms | 2,703.7 ms |
| Initial-pod median handler thread CPU | 20.07 ms | 20.08 ms |
| Peak sampled accept-queue depth among initial pods | 0 | 94 |
| Client TCP connect p95 | 0.26 ms | 0.22 ms |

Of the delayed condition's 262 late-window deadline misses, **248 (94.7%)** were assigned to the two starting pods. Both conditions routed exactly 578 of 1,200 late-window arrivals to their starting pods. The delayed condition recorded 121 late-window client timeouts. All 121 had completed TCP connection setup and 119 were still waiting for the first response byte when the client timed out. Both initial pods also recorded more throttled CPU periods in their sampled late intervals under the gate (191 and 147 versus 87 and 86). Those intervals cover roughly 28–29 seconds. All four pods in both conditions recorded zero increments in the sampled listen-overflow and listen-drop counters.

The traces point to persistent waiting on the starting pods as the next mechanism to test. A higher CPU quota on the starting pods at a common post-scale time could test whether quota pressure limits their ability to drain queued work. Before treating it as a controlled intervention, verify that the quota actually takes effect without replacement or restart and hold readiness, replica timing, traffic, and CPU requests fixed. The present observations establish neither the causal effect of throttling nor each request's time in the listen queue.

## Rebuild the summary

[The archived diagnostic pair](runs/offnode-diagnostic-pair-01) contains the protocol, request logs, readiness and replica samples, matching server logs, and a generated summary:

```sh
python3 experiments/readiness/paired/analyze_diagnostic_pair.py experiments/readiness/paired/runs/offnode-diagnostic-pair-01
```

The historical run paths in this note refer to the files inside the [off-node trace archives](../offnode-archives/README.md).
