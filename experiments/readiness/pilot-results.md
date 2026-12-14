# Exploratory HPA pilot

Six single-node trials used stock CPU HPA. The 120-second burst offered 65 requests/s. Each trial offered 400 warm-up requests and 7,800 burst requests. The work and readiness probe shared an HTTP server during this pilot.

| Trial | Warm-up timeouts | Burst HTTP 200 | Original recovery (s) | Arrival-deadline recovery (s) |
| --- | ---: | ---: | ---: | ---: |
| 1 normal | 0 | 6,121 | Unobserved | 90 |
| 1 delayed | 0 | 3,053 | Unobserved | Unobserved |
| 2 delayed | 14 | 4,525 | Unobserved | Unobserved |
| 2 normal | 7 | 6,267 | 90 | 90 |
| 3 normal | 0 | 5,881 | 100 | 100 |
| 3 delayed | 3 | 5,541 | 120 | 115 |

The original rule used two consecutive five-second windows with p99 dispatch-to-reply latency at or below 250 ms and at least 309 successful completions in each. The arrival-deadline rule required at least 309 of 325 arrivals to return HTTP 200 within 250 ms of scheduled arrival in each of two consecutive windows. Recovery is measured at the end of the second window. An unobserved recovery means the trial did not meet the rule by burst second 120.

Before the first recorded scale action, Kubernetes logged a probe timeout on each starting pod in each trial. The reanalysis also records warm-up timeouts and one sampled starting pod becoming unready before scale-out. The off-node experiment used a separate health container and a revised client and server harness.

[Machine-readable pilot table](../../tables/table-iii-pilot.csv) · [Pilot reanalysis](../../expected/pilot-reanalysis.md) · [Archived measured trials](measured)
