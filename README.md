# Request Deadline Recovery After Kubernetes Scale-Out

This study examines how long scheduled HTTP requests continue to miss their deadlines after added Kubernetes pods begin serving traffic.

## Study and results

The load generator and work pods ran on separate Kubernetes nodes in the same Docker Desktop VM on one physical host. The synthetic workload opened a new HTTP/1.0 connection per request. A request was on time if an HTTP 200 completed within 250 ms of its scheduled arrival; all offered requests, including timeouts, remained in the denominator.

| Comparison | Design and outcome window | Median paired difference in on-time success |
| --- | --- | ---: |
| Scripted scale-out | 20 pairs with 0-s and 20-s readiness gates; burst seconds [45, 75) | 22.2 percentage points (95% bootstrap interval: 20.6–24.1) |
| Stock CPU HPA | 20 pairs with 0-s and 20-s gates; full 75-s burst | 17.2 percentage points (95% bootstrap interval: 14.9–27.6) |
| Delay sweep | Five blocks with 0-, 5-, 10-, 20-, and 40-s gates; burst seconds [75, 105) | 40-s gate: 24.2 points lower than its paired 0-s trial |

Differences compare normal readiness with delayed readiness. In every scripted trial, at least one added pod returned a successful reply before the primary window began. An exploratory diagnostic pair examined which pods handled late requests. In ten follow-up pairs under the 20-s gate, raising the starting pods’ CPU limits from 350 to 700 mCPU improved on-time success in seconds [50, 75) by a median of 13.3 percentage points (95% bootstrap interval, 11.9 to 15.4). These findings are specific to the recorded workload and environment.

The [frozen protocol](experiments/readiness/offnode-study-v1-protocol.md) and [schedule](experiments/readiness/offnode-study-v1-schedule.json) describe the planned comparisons. The [results guide](manuscript/results/README.md) links exact counts, paired estimates, and figures. The [archive inventory](experiments/readiness/offnode-archives/README.md) describes the saved traces.

## Reproduce the ACM paper results

Use Python 3.12 or later. From the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r manuscript/results/requirements.txt
MPLCONFIGDIR=/tmp/kubernetes-survey-mpl .venv/bin/python manuscript/results/reproduce_offnode.py
```

The rebuild reads saved traces without starting Kubernetes. It checks 20 scripted pairs, 20 HPA pairs, 25 sweep trials, and the diagnostic and quota pairs; checks the five numeric CSVs against the archived results; and regenerates both figures. It extracts traces to a temporary directory and writes results to `reproduced/offnode/`. Allow about 750 MiB of temporary disk space. Pass `--output` with a new directory to run it again, or `--strict-figures` to require byte-identical figure PDFs. Figure bytes can vary with plotting libraries and fonts.

| Paper output | Data or figure |
| --- | --- |
| Main paired effects and confidence intervals | [main-effects.csv](manuscript/results/main-effects.csv) |
| Per-pair counts, timings, phase, and recovery | [paired-counts.csv](manuscript/results/paired-counts.csv) |
| Sweep trial counts and summary | [sweep-counts.csv](manuscript/results/sweep-counts.csv), [sweep-summary.csv](manuscript/results/sweep-summary.csv) |
| Exploratory quota comparison | [quota-check.csv](manuscript/results/quota-check.csv) |
| CPU calibration, backlog model, sweep recovery, and ten quota pairs | [Follow-up data and replay instructions](followup/README.md) |
| Paper figures | [recovery timeline](manuscript/results/recovery-timeline.pdf), [readiness sweep](manuscript/results/readiness-sweep.pdf) |

## Repository structure

| Path | Contents |
| --- | --- |
| [`experiments/readiness/offnode-study-v1-protocol.md`](experiments/readiness/offnode-study-v1-protocol.md) | Experimental design, outcome definitions, and validation rules. |
| [`experiments/readiness/offnode-study-v1-schedule.json`](experiments/readiness/offnode-study-v1-schedule.json) | Trial order, readiness gates, workload settings, and bootstrap configuration. |
| [`experiments/readiness/offnode-archives/`](experiments/readiness/offnode-archives/) | Compressed raw traces for the scripted, HPA, sweep, and exploratory experiments. |
| [`experiments/readiness/offnode-unattended/`](experiments/readiness/offnode-unattended/) | Main-study summary, status, and execution log. |
| [`experiments/readiness/paired/`](experiments/readiness/paired/) | Workload, scripted experiment, and diagnostic analysis code. |
| [`experiments/readiness/hpa-paired/`](experiments/readiness/hpa-paired/) | HPA experiment and analysis code. |
| [`manuscript/results/`](manuscript/results/) | Result tables, figures, and scripts to rebuild them from the archives. |
| [`literature-review/`](literature-review/) | Screening decisions, evidence matrix, and related-work audit. |
| [`followup/`](followup/) | CPU calibration, frozen model, raw quota trials, and replay instructions. |

The [study runner](experiments/readiness/run_offnode_study.py), protocol, and schedule describe how the experiments were conducted. A fresh run requires a suitable dedicated Kubernetes environment and produces new measurements.
