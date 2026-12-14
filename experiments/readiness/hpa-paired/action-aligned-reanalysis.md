# Exploratory HPA reanalysis aligned to the first recorded scale action

Recorded December 14, 2026. Uses all six retained stock CPU HPA trials in run 02. The original analysis starts at scheduled burst onset and covers all 75 seconds. This reanalysis starts at the first recorded HPA scale action and compares equal durations under continuing burst load. The windows are exploratory.

## Method

The time origin is `status.lastScaleTime` from the first archived poll where `status.desiredReplicas` exceeded two. Convert the scheduled burst onset to wall time using the load generator's saved wall and monotonic reference readings, then subtract it from the recorded HPA timestamp. Subtract that offset from each request's scheduled time relative to burst onset to get its action-relative arrival time. HPA timestamps have one-second resolution. The poll and clock alignment add uncertainty.

For a window [start, end), count all burst requests with an action-relative scheduled arrival in that interval. An arrival is on time if the status is HTTP 200 and the recorded finish is within 250 ms of the scheduled arrival. Cool-down arrivals are excluded. At 40 requests/s, a complete 15-, 30-, or 10-second window contains 600, 1,200, or 400 arrivals, respectively. Percentage-point gaps are normal minus delayed, computed from the exact counts.

## Equal-window outcomes

Each cell gives on-time counts with normal / delayed readiness. The final column starts at action second 25 because the first successful reply from an added pod had been recorded before then in all six trials. It is a separate diagnostic outcome.

| Pair | First action, burst s (normal / delay) | 0–15 s after action (per 600) | 15–30 s (per 600) | 0–30 s (per 1,200) | 0–30 s gap (pp) | 25–35 s (per 400) | 25–35 s gap (pp) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 37.08 / 22.62 | 226 / 0 | 397 / 76 | 623 / 76 | 45.58 | 370 / 93 | 69.25 |
| 2 | 38.03 / 22.60 | 226 / 0 | 329 / 101 | 555 / 101 | 37.83 | 342 / 124 | 54.50 |
| 3 | 23.05 / 37.76 | 116 / 0 | 338 / 154 | 454 / 154 | 25.00 | 370 / 204 | 41.50 |

The median paired gap was **37.8 percentage points** over the first 30 seconds after the recorded action and **54.5 points** over seconds 25–35. In the 15 seconds before the recorded action, 0 of 600 arrivals were on time in every trial. First successful new-pod replies were recorded 3.3–4.4 seconds after action with normal readiness and 21.8–22.0 seconds after action with the gate.

**Incomplete later window.** The [30, 45) action-relative window extends beyond the 75-second burst in pair 1 normal (316 of 600 expected arrivals), pair 2 normal (278), and pair 3 delayed (289). The other three trials each have 600 arrivals in this window. No pair has both conditions complete, so no paired result is reported for it.

## What the comparison supports

The late gap is visible in the HPA archive even when the observation window starts at the first recorded scale action. The original **14.1-point** median describes the entire burst and should remain labeled as the burst-relative result. These estimates use different request cohorts.

The delayed HPA action was about 14.46 and 15.42 seconds earlier in pairs 1 and 2 and 14.71 seconds later in pair 3, calculated from the unrounded timestamps. Those offsets are close to the configured 15-second Metrics Server resolution. The archived aggregate HPA status lacks per-pod CPU sample timestamps, sample ages, and effective HPA reconciliation timing. It cannot establish that Metrics Server phase caused the shifts.

Action alignment gives each condition the same observation duration after the recorded action. It does not equalize the time already spent under burst load or the scaling trajectory. The first desired counts were 4/3, 4/3, and 3/4 (normal/delayed). Peak observed desired counts were 4/4, 4/4, and 5/4. The aligned gaps therefore describe the behavior of these six trials with stock HPA in the loop. They do not isolate the readiness effect or explain the cause of the post-reply misses.

## Evidence

The [pinned run directory](https://github.com/iHarshSinha/KubernetesSurvey/tree/30b553e02aed8401ccccf3fd02db293e53d171e3/experiments/readiness/hpa-paired/runs/02) contains the request records, configurations, and state polls for the six trials, plus the protocol, environment and summary. All 21 inputs matched the pinned bytes and the local checksum manifest. The first scale timestamps and first successful new-pod replies were recovered independently from the raw files and agreed with the archived summary. Only scheduled burst arrivals enter the table above.

The historical run paths in this note refer to the files inside the [off-node trace archives](../offnode-archives/README.md).
