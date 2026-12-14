# Off-node HPA timing smoke test

Ran one normal-readiness trial on the [two-node Minikube setup](../paired/offnode-smoke.md) with the instrumented request client. The trace used a 20-second warm-up, a 75-second burst at 40 requests/s, and a 5-second cool-down. The stock HPA targeted 65% of requested pod CPU and allowed 2–8 replicas. The load pod issued no scripted scale request. Metrics Server used `--metric-resolution=15s`.

Every poll saves the namespaced Metrics API response, including its pod CPU quantities, timestamps, and measurement windows. It then saves HPA status, Deployment, Pods and EndpointSlices in a separate request. Host timestamps bracket both requests. The client records a wall-clock and monotonic reference for scheduled burst onset. For each pod metric timestamp, the end of the first poll that returned it bounds when the observer saw it. The first HPA action is `status.lastScaleTime` from the first saved status with more than two desired replicas. API observation, the underlying metric timestamp, and the controller action are distinct times. The latest sample seen by this observer does not establish which resource sample HPA consumed. [Kubernetes resource metrics pipeline](https://kubernetes.io/docs/tasks/debug/debug-cluster/resource-metrics-pipeline/)

## Observed timing

- **Collection:** 147 poll cycles completed without recorded query errors. All 3,250 scheduled requests were logged. The load generator's p99 dispatch lag was 5.23 ms. The recorded pod placements put the load and work on different nodes.
- **Metrics API refresh:** Both starting pods produced nine distinct metric timestamps. All nine updates first appeared for both pods in the same observer poll. Consecutive observed refreshes were about 15.0–15.1 seconds apart in this smoke test. The pod metric timestamps themselves were 10–20 seconds apart across the two pods. Their reported CPU averaging windows spanned approximately 10.0–24.2 seconds.
- **Burst timing:** The burst began 3.34 seconds after the last observed common refresh. The underlying pod timestamps in that refresh were 8.79 and 19.79 seconds before burst onset. The next common refresh was observed 11.71 seconds after burst onset.
- **Scale action:** The first HPA status with a desired count above two reported four replicas at burst second 38.21. The saved SuccessfulRescale event also reports a new size of four and the same Kubernetes timestamp. The first completed HTTP 200 from an added pod arrived at burst second 41.65.
- **Observation limit:** At the recorded scale timestamp, the most recent samples already seen by our poll had timestamp ages of 23 and 26 seconds. This gives sample ages for the observer, not the HPA controller. No HPA-specific controller flags appeared in the inspected command line. The run did not record reconciliation inputs.

## Plan for the repeated trials

Use the first poll in which both initial pods report new metric timestamps as the operational refresh marker. For the protocol, define early and late offsets from an observed common refresh, shift the start of the entire workload trace while retaining the same 20-second warm-up, and verify the realized offset from saved polls for every trial. This smoke shows that a common refresh can be observed. It leaves repeatability of deliberate phase placement for the larger run.

Keep the whole-burst estimate as the service outcome and report a prespecified scale-action-relative outcome with exact per-trial coverage. Record phase deviations, incomplete post-action windows, and runs where HPA never scales. These cases need explicit rules before collecting the main pairs.

## Reproduction

[Saved timing records](runs/offnode-hpa-timing-01) include the raw Metrics API and Kubernetes state snapshots, configuration, request trace, clock observations, events, and the generated summary. To rebuild the summary without a live cluster:

```sh
python3 experiments/readiness/hpa-paired/timing_smoke.py --replay experiments/readiness/hpa-paired/runs/offnode-hpa-timing-01
```

The historical run paths in this note refer to the files inside the [off-node trace archives](../offnode-archives/README.md).
