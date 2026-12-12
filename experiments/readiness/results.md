# Results of the local HPA readiness experiment

A CPU-based HPA was tested in six measured trials, three with normal readiness and three with a 20-second readiness gate. During the 120-second burst, the median successful response share was **78.5% with normal readiness and 58.0% with the gate**. The median first additional ready endpoint appeared **20.7 seconds later** with the gate. **2 of 3 control trials and 1 of 3 delayed trials** reached the prespecified joint recovery criterion within the burst. These are descriptive results for this workload and cluster.

The [provenance and attribution record](provenance.md) documents the sources that informed this illustrative experiment, related published approaches, and the origin of the local code and measurements.

## Test conditions

Kubernetes v1.37.0 ran on one Minikube node using Docker Desktop on an M4 Pro Mac. Docker applied a four-CPU and 5 GiB limit to the node container. Metrics Server sampled every 15 seconds. The HPA targeted 65% CPU utilization with two to eight replicas. Each replica requested 250 mCPU and had a 350 mCPU limit. A request consumed approximately 20 ms of thread CPU time. The same generator sent 10 requests/s for 40 seconds, 65/s for 120 seconds, then 10/s for 35 seconds in each trial. The client used a 4-second timeout. The initial two pods were ready before load generation. The conditions were run in the order control, delay, delay, control, control, delay. [Protocol](../pilot-protocol.md) · [Environment](measured/environment.json)

## Results by condition

| Outcome | Normal readiness | +20 seconds |
|---|---:|---:|
| First desired replica increase, median (range) from burst onset | 35.3 s (20.9–35.5) | 35.4 s (20.9–80.8) |
| First extra ready endpoint, median (range) from burst onset | 35.3 s (20.9–35.5) | 56.1 s (41.7–101.5) |
| First new pod startup to Ready, median (range) | 1.0 s (0.0–1.0) | 21.0 s (20.0–21.0) |
| Burst request successes, median | 78.5% | 58.0% |
| Burst timeouts, median out of 7,800 requests | 1,679 | 3,275 |
| Joint recovery observed within burst | 2/3 | 1/3 |

![Successful-request p99 and successful completion rate during the burst](burst-response.png)

Joint recovery requires two consecutive 5-second windows where p99 among successes is at most 250 ms and successful completions reach at least 95% of offered load (61.75/s). Recovery time is measured at the end of the second window. A dash means the criterion was unobserved by 120 seconds. Success share counts burst-scheduled requests that ultimately returned HTTP 200 within their timeout. The figure counts successful completions within each window. Completions can temporarily exceed 65/s as queued requests drain. Bands show the full range across three trials per condition.

## Individual trials

| Trial | Scale-out observed (s) | Extra ready endpoint observed (s) | Successful burst requests | Throughput-only recovery (s) | Joint recovery (s) |
|---|---:|---:|---:|---:|---:|
| [01-control](measured/01-control/requests.json) | 35.3 | 35.3 | 6,121/7,800 (78.5%) | 65 | — |
| [01-delay](measured/01-delay/requests.json) | 80.8 | 101.5 | 3,053/7,800 (39.1%) | — | — |
| [02-delay](measured/02-delay/requests.json) | 35.4 | 56.1 | 4,525/7,800 (58.0%) | — | — |
| [02-control](measured/02-control/requests.json) | 20.9 | 20.9 | 6,267/7,800 (80.3%) | 60 | 90 |
| [03-control](measured/03-control/requests.json) | 35.5 | 35.5 | 5,881/7,800 (75.4%) | 90 | 100 |
| [03-delay](measured/03-delay/requests.json) | 20.9 | 41.7 | 5,541/7,800 (71.0%) | 90 | 120 |

Throughput-only recovery uses the same two-window rule and omits the latency criterion. The Kubernetes times are first observations from polling at roughly two-second intervals. The small apparent zero gap in some rows means both changes were observed in the same poll.

## Interpretation and limits

The directly checked effect of the gate is the extra time between a new container starting and Kubernetes marking it Ready. Time from burst onset to usable capacity also includes CPU sampling, the HPA decision and provisioning. The two conditions showed variation in when the first scale decision was observed. In the most delayed trial, the HPA had already spent roughly 81 seconds in the burst before requesting more replicas. This helps explain why the observed difference in time to an extra ready endpoint can exceed the imposed gate.

The pre-scale snapshots show temporary loss of readiness among the initial replicas in `01-delay`. This occurred before an added pod could be affected by the treatment. That variability limits causal attribution of the full burst-to-readiness and timeout differences to the 20-second gate. The request p99 is computed among successes, so read it beside throughput and timeout counts. The test uses three repeats per condition and one synthetic endpoint on a single node.

All six measured trials recorded 8,550 scheduled requests (51,300 total), returned HPA CPU metrics, and observed scale-out and extra ready endpoints. The generator’s worst trial-level p99 dispatch lag was 6.4 ms. The two 75-second smoke runs informed the longer burst. An attempted measured run picked up the earlier burst from the mounted ConfigMap and another was interrupted. Both are retained separately. The six measured runs used one immutable workload configuration. [Processed summary](summary.json) · [Runner and data guide](README.md)

**Discussion prompt.** In the first delayed trial, reconstruct the path from burst to HPA decision to ready endpoint. Which part was imposed by the experiment, and which parts could vary if the burst started one sampling interval earlier?
