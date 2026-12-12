# HPA readiness-delay pilot

## Research question

With identical offered load, resource settings and CPU-based HPA configuration, how much does delaying the readiness of newly created replicas change the time to recover p99 latency and successful throughput after a burst?

## Local environment check

The Mac reports Apple M4 Pro, 12 CPU cores, 24 GB RAM and about 51 GiB free disk space. Docker Desktop, kubectl and Minikube are installed. The Docker daemon was unreachable and kubectl had no current context. Minikube could not inspect profiles because it attempted to create a directory outside the workspace. Kubernetes and its metrics API remain unverified. No cluster was started.

## Proposed pilot

- Use an isolated local cluster and a small ARM64-compatible HTTP app with a CPU-bound endpoint. Begin each trial with two healthy replicas and the same HPA configuration. Use an open-loop load generator and verify that it can sustain the offered rate.
- Compare normal readiness with 20 seconds of additional readiness delay for newly created replicas. Use a readiness gate that adds negligible CPU work. Wait for the two initial replicas to settle in both conditions. Keep startup work, probe configuration, CPU requests and limits, and the load trace fixed.
- Calibrate three load phases in a smoke test: steady traffic below two replicas’ capacity, a step up that triggers scale-out without saturating cluster CPU, and a return to steady traffic. Fix the chosen trace and recovery criterion before the repeated runs. Confirm that readiness timing differs by the intended amount.
- Timestamp the burst onset, desired replica increase, new traffic-ready endpoints and latency recovery. Record windowed p99 for successful responses together with successful requests per second, failures and timeouts. Capture CPU usage and HPA events to see whether readiness also changes subsequent controller decisions.
- Alternate control and treatment order over at least three runs per condition if the smoke test passes. Reset to two healthy replicas and wait for load and resource usage to settle between trials. Report individual runs and variation alongside the summary.

First execution milestone is a smoke test confirming that CPU metrics reach the HPA, the burst triggers scale-out, and the readiness gate changes when capacity begins serving traffic. The pilot illustrates an operational factor surfaced by the literature. See the [evidence synthesis](../literature-review/synthesis.md).

## Smoke-test configuration

The runner uses Minikube profile `hpa-readiness` and namespace `hpa-study`. The cluster is configured for 4 virtual CPUs and 5 GiB RAM. Each request consumes about 20 ms of thread CPU time. Each app pod requests 250 mCPU and is limited to 350 mCPU. The HPA targets 65% CPU utilization with 2–8 replicas. The proposed trace is 40 s at 10 requests/s, 75 s at 65 requests/s, then 35 s at 10 requests/s. The generator issues new requests on schedule and uses a 4-second timeout.

Recovery is the end of the second consecutive 5-second burst window where successful-request p99 is at most 250 ms and completions are at least 95% of offered throughput. If the criterion is not reached within the burst, record recovery as unobserved during the burst. Request p99 uses requests scheduled in that window; throughput uses requests completed in the window. Treat runs as valid only when both starting replicas are present, HPA reports CPU utilization and scales out, a new endpoint becomes ready, all scheduled observations are recorded, and the load generator's p99 dispatch lag is at most 50 ms. Smoke runs check the parameters before they are used for final repetitions.

The smoke tests used the original 75-second burst. The normal-readiness smoke test scaled from two replicas and reached the eight-replica cap, but did not meet the latency recovery criterion by the end of the burst. The measured comparison extends the burst to 120 seconds in both conditions to observe more of recovery under sustained load. The rate, warm-up, cooldown, HPA settings and recovery criterion are unchanged. Smoke-test runs are retained separately.
