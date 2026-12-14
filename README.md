# Request Deadline Recovery After Kubernetes Scale-Out

This repository accompanies the six-page ACM paper [Request Deadline Recovery After Kubernetes Scale-Out](manuscript/acm/ltb2027-paper.pdf). It includes the [LaTeX source bundle](manuscript/acm/ltb2027-acm-source.zip), experiment protocols, archived traces, analysis code, and figures. The study examines how long scheduled HTTP requests continue to miss their deadlines after added Kubernetes pods begin serving traffic.

## Study and results

The load generator and work pods ran on separate Kubernetes nodes in the same Docker Desktop VM on one physical host. The synthetic workload opened a new HTTP/1.0 connection per request. A request was on time if an HTTP 200 completed within 250 ms of its scheduled arrival; all offered requests, including timeouts, remained in the denominator.

| Comparison | Design and outcome window | Median paired difference in on-time success |
| --- | --- | ---: |
| Scripted scale-out | 20 pairs with 0-s and 20-s readiness gates; burst seconds [45, 75) | 22.2 percentage points (95% bootstrap interval: 20.6–24.1) |
| Stock CPU HPA | 20 pairs with 0-s and 20-s gates; full 75-s burst | 17.2 percentage points (95% bootstrap interval: 14.9–27.6) |
| Delay sweep | Five blocks with 0-, 5-, 10-, 20-, and 40-s gates; burst seconds [75, 105) | 40-s gate: 24.2 points lower than its paired 0-s trial |

Differences compare normal readiness with delayed readiness. In every scripted trial, at least one added pod returned a successful reply before the primary window began. An exploratory diagnostic pair and a single quota-intervention pair investigate what happened at the starting pods; they do not estimate the mechanism's variation across runs. These findings are specific to the recorded workload and environment.

The [frozen protocol](experiments/readiness/offnode-study-v1-protocol.md) and [schedule](experiments/readiness/offnode-study-v1-schedule.json) describe the planned comparisons. The [results guide](manuscript/results/README.md) links exact counts, paired estimates, and figures. The [archive inventory](experiments/readiness/offnode-archives/README.md) describes the saved traces.

## Reproduce the paper's results

Use Python 3.12 or later. From the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r manuscript/results/requirements.txt
MPLCONFIGDIR=/tmp/kubernetes-survey-mpl .venv/bin/python manuscript/results/reproduce_offnode.py
```

The rebuild reads saved traces without starting Kubernetes. It checks 20 scripted pairs, 20 HPA pairs, 25 sweep trials, and the diagnostic and quota pairs; compares the five numeric CSVs with the ACM source bundle; and regenerates both figures. It extracts traces to a temporary directory and writes results to `reproduced/offnode/`. Allow about 750 MiB of temporary disk space. Pass `--output` with a new directory to run it again, or `--strict-figures` to require byte-identical figure PDFs. Figure bytes can vary with plotting libraries and fonts.

| Paper output | Data or figure |
| --- | --- |
| Main paired effects and confidence intervals | [main-effects.csv](manuscript/results/main-effects.csv) |
| Per-pair counts, timings, phase, and recovery | [paired-counts.csv](manuscript/results/paired-counts.csv) |
| Sweep trial counts and summary | [sweep-counts.csv](manuscript/results/sweep-counts.csv), [sweep-summary.csv](manuscript/results/sweep-summary.csv) |
| Exploratory quota comparison | [quota-check.csv](manuscript/results/quota-check.csv) |
| Paper figures | [recovery timeline](manuscript/results/recovery-timeline.pdf), [readiness sweep](manuscript/results/readiness-sweep.pdf) |

## Build the ACM manuscript

Extract the [source ZIP](manuscript/acm/ltb2027-acm-source.zip) into a separate directory and run:

```sh
tectonic ltb2027-paper.tex
```

The bundle contains the LaTeX source, bibliography, figures, result CSVs, and ACM template files. A first Tectonic build may need network access for its TeX bundle.

## Earlier experiments and literature review

The [earlier evidence snapshot](https://github.com/iHarshSinha/KubernetesSurvey/tree/30b553e02aed8401ccccf3fd02db293e53d171e3) contains the six-trial pilot and earlier single-node records. The pilot and the earlier IEEE manuscript are separate from the off-node estimates in the ACM paper. The [screening log](literature-review/screening-log.md), [evidence matrix](literature-review/evidence-matrix.md), and [milestone audit](literature-review/milestone-audit.md) document the related-work review.

The legacy `reproduce.py` and `run_paper.py` target the earlier single-node experiments, not the ACM paper's 20-pair off-node study. The legacy checksum manifest includes the original README, so run the older rebuild from an unchanged checkout of commit `e24bde8` rather than from this updated checkout:

```sh
git archive e24bde8 | tar -x -C /path/to/empty-directory
cd /path/to/empty-directory
python3 reproduce.py
```

Use the [off-node study protocol](experiments/readiness/offnode-study-v1-protocol.md), [schedule](experiments/readiness/offnode-study-v1-schedule.json), and [study runner](experiments/readiness/run_offnode_study.py) when planning a fresh experiment. New runs produce new measurements and require a suitable dedicated Kubernetes environment; the archived-data rebuild does not.
