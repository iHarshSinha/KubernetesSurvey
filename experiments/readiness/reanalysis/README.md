# Reanalysis of the six archived HPA trials

The imposed readiness gate added 20–21 seconds from container start to Pod Ready in all three delayed trials. Aligning p99 and successful-request counts to the same arrival cohort leaves the original recovery times unchanged. A separate measure based on the share of offered requests that met a 250 ms deadline changes two trial outcomes. Both starting pods recorded readiness-probe header timeouts before the first recorded HPA scale event in every trial. These records do not establish what caused the timeouts or how much the imposed gate contributed to the observed request losses.

This is a retrospective analysis of the existing 120-second bursts. The raw data, workload, runner, original analyzer and original summary are covered by the [SHA-256 manifest](original-files.sha256). The original pilot results remain in [results.md](../results.md).

## Capacity and traffic by trial

Times are in seconds relative to the scheduled burst onset. Rows are in execution order. “HPA status” is the `lastScaleTime` on the first sample whose desired count was greater than two. “HPA poll” and “Endpoint poll” use the observer's timestamp taken before the combined Kubernetes query. Pod start and Ready use Kubernetes timestamps for the first new pod in the first ready EndpointSlice observation. If the poll contains multiple ready pods, the original analyzer uses the first encountered. “First new reply” uses the earliest completed HTTP 200 with a new pod's ID among burst-scheduled requests. “Same pod” means that reply came from the selected endpoint pod.

| Trial | Desired | HPA status | HPA poll | Container start | Pod Ready | Endpoint poll | First new reply | Reply from endpoint pod |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 01-control | 4 | 32.99 | 35.34 | 33.99 | 33.99 | 35.34 | 35.25 | same pod |
| 01-delay | 4 | 78.56 | 80.81 | 78.56 | 99.56 | 101.50 | 100.20 | 101.28 |
| 02-delay | 4 | 33.04 | 35.37 | 34.04 | 55.04 | 56.08 | 55.28 | same pod |
| 02-control | 3 | 18.41 | 20.93 | 18.41 | 19.41 | 20.93 | 20.50 | same pod |
| 03-control | 4 | 33.81 | 35.46 | 33.81 | 34.81 | 35.46 | 35.47 | 35.58 |
| 03-delay | 3 | 18.29 | 20.94 | 19.29 | 39.29 | 41.67 | 40.22 | same pod |

Kubernetes event times are stored at one-second resolution. Polls are separated by about 2.07 seconds including collection time, and the host, Kubernetes and load generator timestamps have no recorded clock-offset calibration. The decimals show offsets in the saved records. They do not establish subsecond cross-source ordering. The observed HPA poll and endpoint poll coincide in the normal trials. The corresponding Kubernetes `lastScaleTime` to selected Pod Ready interval is 1 second in each normal trial and 21, 22 and 21 seconds in the delayed trials. In all runs, measuring only from burst onset would combine controller reaction, pod startup and service routing.

## Recovery by trial

Each five-second burst window contains 325 offered requests. The success threshold is 309 requests, the smallest integer meeting 95%. Each rule reports the end of the second consecutive qualifying window. A dash means the rule was unobserved within the burst. A recovery value of 120 means the final two windows qualified. Warm-up had 400 requests per trial and the burst had 7,800.

- **Original recovery.** The p99 among successful requests scheduled in the window is at most 250 ms from dispatch, and at least 309 successful responses from any arrival cohort complete in the window.
- **Aligned p99 + success.** The original successful-request p99 rule is retained. At least 309 of the same 325 offered requests must eventually succeed within their configured timeout.
- **On-time success.** At least 309 of the 325 offered requests must return HTTP 200 within 250 ms of scheduled arrival, including dispatch lag. Timeouts and slow successes count against the offered-load denominator.

| Trial | Warm timeouts | Burst HTTP 200 | Burst timeouts | Original pod unready poll | Original recovery | Aligned p99 + success | On-time success |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 01-control | 0 | 6121 | 1679 | — | — | — | 90 |
| 01-delay | 0 | 3053 | 4747 | 31.24 | — | — | — |
| 02-delay | 14 | 4525 | 3275 | — | — | — | — |
| 02-control | 7 | 6267 | 1533 | — | 90 | 90 | 90 |
| 03-control | 0 | 5881 | 1919 | — | 100 | 100 | 100 |
| 03-delay | 3 | 5541 | 2259 | — | 120 | 120 | 115 |

The original and aligned rules both recover in two normal trials and one delayed trial. The on-time rule recovers in all three normal trials and one delayed trial. It recovers at 90 seconds in `01-control`, where the other rules never qualified, and at 115 seconds in `03-delay`, five seconds earlier. The on-time rule combines latency and reliability in a single offered-request denominator. Its 95% threshold permits a larger slow fraction among successes than a successful-request p99 threshold, so earlier recovery under this rule is possible. These two outcomes therefore reflect a changed success criterion. Aligning the two denominators alone did not affect observed recovery in this pilot.

## Starting-pod instability

The warm-up already had client timeouts in `02-delay`, `02-control` and `03-delay`. In `01-delay`, the first poll showing an original pod as unready occurred at 31.24 seconds, before the first desired increase was recorded at 78.56 seconds in HPA status. Kubernetes logged probe timeouts while waiting for response headers on **both** original pods in **every** trial before the first recorded HPA rescale. The table uses the first timestamp of the saved aggregate event for each pod, matched by UID. An isolated probe failure need not change the Pod Ready condition.

| Trial | Original pod | First recorded probe header timeout |
| --- | --- | --- |
| 01-control | readiness-app-7fdcbdf546-mxbrl | 5.99 |
| 01-control | readiness-app-7fdcbdf546-jfwmk | 10.99 |
| 01-delay | readiness-app-76c55c554-zhsl6 | 14.56 |
| 01-delay | readiness-app-76c55c554-g7pxd | 21.56 |
| 02-delay | readiness-app-76c55c554-q45s6 | 8.04 |
| 02-delay | readiness-app-76c55c554-q546m | 11.04 |
| 02-control | readiness-app-7fdcbdf546-wb9pk | 10.41 |
| 02-control | readiness-app-7fdcbdf546-gzwsl | 11.41 |
| 03-control | readiness-app-7fdcbdf546-9kp28 | 9.81 |
| 03-control | readiness-app-7fdcbdf546-xphc7 | 11.81 |
| 03-delay | readiness-app-76c55c554-5vjzx | 10.29 |
| 03-delay | readiness-app-76c55c554-c7wvq | 12.29 |

The records identify the failure mode from the probe client's perspective. They cannot identify the underlying cause or rule out shorter unready intervals between polls. Since the probes and requests shared a server, the follow-up should measure probe responsiveness and service capacity separately. Keep the original observations available alongside any new measurements.

## Reproduce

From the project root:

```sh
shasum -a 256 -c experiments/readiness/reanalysis/original-files.sha256
python3 experiments/readiness/reanalysis/reanalyze.py experiments/readiness/measured
```

The script uses the Python standard library and prints the three tables. No cluster is needed.

## Next experiment

1. Make a separate harness revision. Configure and verify the TCP backlog before the socket listens. Run a burst with fixed replicas to characterize load generation, queueing and probe responsiveness. Separate health handling from the request queue while preserving the experimental readiness gate. Establish a measurable warm-up rule before triggering the trial.
2. Run a randomized paired comparison with the HPA disabled and the same scripted replica increase at the same burst time in both conditions. Measure container start, Pod Ready, endpoint eligibility, first successful traffic and on-time success by scheduled cohort. Record clock alignment or capture comparable event timestamps from a common observer. This estimates the effect of the gate after the same scale action.
3. Repeat with stock HPA enabled to measure the closed-loop response. Fix the primary recovery definition, burst and trial rules before the measured runs. Keep valid trials with no scale-out, no new Ready pod or no recovery and report each explicitly.
