# Reproducibility supplement, version 2

This directory accompanies *From Scale-Out Decisions to Usable Capacity in Cloud-Native Microservices*. It contains the [manuscript snapshot](manuscript/main.pdf), the evidence behind the survey, the experiment harnesses, and the records for the exploratory and paired experiments. Published papers are linked in the survey notes.

## Rebuild the results

From the root of this folder, run the following with Python 3.11 or later.

```sh
python3 reproduce.py
```

The command verifies the file checksums, reads the archived trial records, and rebuilds the exploratory pilot and both paired analyses. It writes JSON, Markdown, and CSV files to `reproduced/` and checks the results against the archived outputs. It needs no network or running Kubernetes cluster.

To rebuild Figure 1 as well, install Matplotlib and NumPy in your Python environment and run:

```sh
python3 reproduce.py --figure
```

The figure was tested with Matplotlib 3.10.9 and NumPy 2.4.4. Different font or PDF libraries can produce different PDF bytes.

## Find the tables and counts

| Output | What it contains |
| --- | --- |
| [Table III](tables/table-iii-pilot.csv) | Warm-up and burst denominators, actual timeouts and HTTP 200 counts, and all three pilot recovery calculations. |
| [Table IV](tables/table-iv-on-time-success.csv) | The three normal/delayed pairs for the scripted primary window, the full scripted burst, and the full HPA burst. |
| [Table V](tables/table-v-milestones.csv) | The 12 retained trials' action times, first and peak desired counts, first Ready pod, endpoint observation, first HTTP 200 from a new pod, and reported HPA recovery. |
| [Exact request counts](tables/request-counts.csv) | Offered, on-time, and missed-deadline request counts for each reported comparison window. |
| [Paired differences](tables/paired-differences.csv) | Normal minus delayed on-time counts and percentage-point drops before rounding. HPA pair 1 records 967 and 545 on-time replies out of 3,000 requests per trial. |
| [Endpoint query intervals](tables/endpoint-poll-intervals.csv) | Start and end times of the last negative and first positive queries, their line numbers in each trial's `state.jsonl`, and the new ready pod names. |

The exporter checks the displayed rows of Tables III to V against [the manuscript source](manuscript/main.tex). Empty recovery fields denote unobserved times in the pilot. Table V uses its recovery status to distinguish unobserved HPA recovery from recovery that the paper does not report for the scripted trials.

The scripted primary window includes requests scheduled from second 15 up to second 45. The HPA primary window covers the full 75-second burst. A request meets the deadline when the client records HTTP 200 within 250 ms of scheduled arrival. Endpoint timestamps are relative to scheduled burst onset and expressed on the host clock using the archived load-process wall-clock and monotonic-clock sample. Their extra digits preserve the saved values for inspection. The last negative and first positive queries are observation intervals, which do not establish the exact time the endpoint became ready.

## Find the data, harnesses, and survey notes

| Item | Where to look |
| --- | --- |
| Survey queries, decisions, and evidence | [Screening log](literature-review/screening-log.md), [evidence matrix](literature-review/evidence-matrix.md), [milestone audit](literature-review/milestone-audit.md), and [bibliography](manuscript/references.bib) |
| Original six-trial pilot | [Original runner](experiments/readiness/run.py), [workload](experiments/readiness/workload.py), [protocol](experiments/pilot-protocol.md), [raw records and environment](experiments/readiness/measured), and [reanalysis](expected/pilot-reanalysis.md) |
| Revised harness and calibration | [Scripted runner](experiments/readiness/paired/run.py), [shared paired workload](experiments/readiness/paired/workload.py), [50 requests/s calibration](experiments/readiness/paired/runs/01), and the `cal-2` and `cal-4` directories in the [40 requests/s run](experiments/readiness/paired/runs/02) |
| Retained scripted trials | [Run directory](experiments/readiness/paired/runs/02), [protocol](experiments/readiness/paired/runs/02/protocol.json), and [environment and pinned image](experiments/readiness/paired/runs/02/environment.json) |
| Retained HPA trials and validation | [HPA runner](experiments/readiness/hpa-paired/run_hpa.py), [run directory](experiments/readiness/hpa-paired/runs/02), [protocol](experiments/readiness/hpa-paired/runs/02/protocol.json), and [environment and pinned image](experiments/readiness/hpa-paired/runs/02/environment.json) |
| Excluded HPA pair 3 attempt | [Retry record](experiments/readiness/hpa-paired/runs/02/retry.json) and [archived first attempt](experiments/readiness/hpa-paired/runs/02/attempt-01-pair03) |

The original pilot's [environment record](experiments/readiness/measured/environment.json) contains the image ID observed for the load pod. The paired environment files contain the pinned image digest used by the revised harness and record the node limits. The runner code defines the Service, Deployment, and HPA settings. The raw snapshots and events show the resources observed during the trials.

The measured trial directories contain request timestamps and status codes, pod IDs, Kubernetes records, and validation output where recorded. The paired analyzers select the retained trials from their protocol files. The archive also preserves the original smoke runs, incomplete pilot attempts, and the initial paired HPA setup that stopped before request collection when Metrics Server was set to 60 seconds. The measured HPA runs used 15 seconds.

The named manuscript and local cluster identifiers are part of the archived record. The reproduction command reads saved files. The archived experiment runners require a dedicated Minikube profile and create experiment resources.
