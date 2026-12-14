# Off-node request and resource diagnostics

The optional `--instrument` mode in [the off-node smoke runner](smoke_offnode.py) uses [the diagnostic workload](diagnostic_workload.py). Requests still use one TCP connection per HTTP/1.0 request to the same ClusterIP Service, with the original 4-second timeout and a 250 ms on-time deadline. The instrumented client adds an `X-Request-ID` header and records dispatch, TCP connection completion, write completion, first response byte, and EOF or failure. The server records when `accept()` returned, entry and exit from the HTTP handler, thread CPU time inside the handler, and active handlers at entry.

Approximately once per second per work pod, the server samples the work container's cumulative cgroup v2 CPU counters and the listener's observed accept-queue depth. It also reads cumulative `ListenOverflows` and `ListenDrops` from the pod's network namespace. Those two counters are namespace-wide. Sampling can miss brief queue peaks. The accept-to-handler interval starts after kernel accept and includes thread dispatch and request parsing. Any waiting in the kernel listen queue precedes the accept timestamp.

The smoke test joins client and handler records by request ID and checks that the pod reported by each successful response matches the pod that logged the handler. Use within-client and within-server timestamp differences. Align the node clocks before comparing absolute client and server times. Timeout rows retain the client stages observed before failure. A timeout with no matching record can occur before handler entry or before logging and cannot be assigned a cause from these records alone.

The instrumentation adds a request header, splits response reads, samples kernel counters, and writes per-request logs. Use the same instrumented setup in both readiness conditions and recalibrate before comparing them. The smoke checks whether the measurements can be collected and joined. Determining the cause requires controlled comparisons.

To repeat on the existing two-node profile, give the runner a fresh output path:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 experiments/readiness/paired/smoke_offnode.py --instrument /tmp/offnode-diagnostic-repeat
```

## Smoke-test attempts

The first attempt completed its traffic trace, but 18 client requests started before their scheduled time by up to 0.953 ms. The join validator rejected this attempt. The instrumented client now checks the clock again after waking and waits if the scheduled time has not arrived. The first attempt's raw logs are retained separately.

The retry passed the placement, traffic, and timing checks. All 1,350 client requests, including 72 client timeouts, joined to a handler record. All 1,278 HTTP 200 replies joined to their reported serving pod. The load generator's p99 dispatch lag was 6.04 ms. Cgroup and TCP samples were collected on all four work pods. Median handler CPU time was 20.12 ms. These numbers describe this smoke run alone.

- [Validated run](runs/offnode-diagnostic-01) contains the config, client trace, per-pod logs, and validation reports.
- [First attempt](runs/offnode-diagnostic-attempt-01) preserves the trace and logs from before the timing fix.

The historical run paths in this note refer to the files inside the [off-node trace archives](../offnode-archives/README.md).
