# Reproducibility supplement, version 2

This directory accompanies *Request Deadline Recovery After Kubernetes Scale-Out*. It contains the [LTB 2027 ACM submission PDF](manuscript/acm/ltb2027-paper.pdf), the [ACM LaTeX source ZIP](manuscript/acm/ltb2027-acm-source.zip), the [six-trial pilot table](experiments/readiness/pilot-results.md), and the records for the earlier single-node trials. The paper figures and summary tables for the off-node study are in the ACM source ZIP. This checkout also contains the off-node traces and analysis used for the ACM paper. The [earlier evidence snapshot](https://github.com/iHarshSinha/KubernetesSurvey/tree/30b553e02aed8401ccccf3fd02db293e53d171e3) identifies the public commit for the pilot and earlier experiment records.

## Reproduce the ACM paper results

Use Python 3.12 or later. From the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r manuscript/results/requirements.txt
MPLCONFIGDIR=/tmp/kubernetes-survey-mpl .venv/bin/python manuscript/results/reproduce_offnode.py
```

This reads the saved traces without running Kubernetes. It recomputes the results for 20 scripted pairs, 20 HPA pairs, 25 sweep trials, and the diagnostic and quota pairs. It compares the five numeric CSVs with the copies in the ACM source ZIP, independently rebuilds the HPA trial and exploratory pair summaries, and regenerates both paper figures. The traces are extracted into a temporary directory and the results stay in `reproduced/offnode/`. Use `--output` with a new path for another run. Allow about 750 MiB of temporary disk space. Use `--strict-figures` to require byte-identical PDFs. The figure bytes can vary with the plotting environment.

See the [frozen protocol](experiments/readiness/offnode-study-v1-protocol.md), [randomized schedule](experiments/readiness/offnode-study-v1-schedule.json), [result tables](manuscript/results/README.md), and [archive inventory](experiments/readiness/offnode-archives/README.md).

## Reproduce the earlier single-node results

From the root of this folder, run the following with Python 3.11 or later.

```sh
python3 reproduce.py
```

The command verifies the file checksums, reads the archived trial records, and rebuilds the exploratory pilot and both paired analyses. It writes JSON, Markdown, and CSV files to `reproduced/` and checks the results against the archived outputs. It needs no network or running Kubernetes cluster.

To rebuild the figure from the earlier IEEE manuscript, install Matplotlib and NumPy in your Python environment and run:

```sh
python3 reproduce.py --figure
```

The figure was tested with Matplotlib 3.10.9 and NumPy 2.4.4. Different font or PDF libraries can produce different PDF bytes.

## Build the manuscript

To rebuild the LTB 2027 submission, extract the [ACM LaTeX source ZIP](manuscript/acm/ltb2027-acm-source.zip) into a separate directory and run `tectonic ltb2027-paper.tex` there. The ZIP includes the source, bibliography, both figures, verified result CSVs, and ACM template files.

### IEEE manuscript snapshot

Build [the IEEE LaTeX source](manuscript/main.tex) with the included `references.bib` and `paired-readiness.pdf`. For a TeX Live installation, use XeLaTeX and BibTeX with IEEEtran, TeX Gyre Termes, and the packages used by the source (`iftex`, `fontspec`, `cite`, `graphicx`, `booktabs`, `tabularx`, `url`, `hyperref`, and `etoolbox`).

```sh
cd manuscript
xelatex -halt-on-error main.tex
bibtex main
xelatex -halt-on-error main.tex
xelatex -halt-on-error main.tex
```

Alternatively, from `manuscript/`, run `tectonic main.tex`. A first Tectonic build may need network access for its TeX bundle. Either command sequence writes `main.pdf`. To preserve the checked-in PDF and keep the original file checksums valid, build in a temporary directory containing copies of the three input files.

## Find the tables and counts

| Output | What it contains |
| --- | --- |
| [Exploratory HPA pilot](experiments/readiness/pilot-results.md) | The six rows moved from the ACM manuscript and their recovery definitions. The [pilot CSV](tables/table-iii-pilot.csv) gives exact counts and all three recovery calculations. |
| [Table IV](tables/table-iv-on-time-success.csv) | The three normal/delayed pairs for the scripted primary window, the full scripted burst, and the full HPA burst. |
| [Table V](tables/table-v-milestones.csv) | The 12 retained trials' action times, first and peak observed HPA desired counts, first Ready pod, endpoint observation, first HTTP 200 from a new pod, and reported HPA recovery. |
| [Exact request counts](tables/request-counts.csv) | Offered, on-time, and missed-deadline request counts for each reported comparison window. |
| [Paired differences](tables/paired-differences.csv) | Normal minus delayed on-time counts and percentage-point drops before rounding. HPA pair 1 records 967 and 545 on-time replies out of 3,000 requests per trial. |
| [Endpoint query intervals](tables/endpoint-poll-intervals.csv) | Start and end times of the last negative and first positive queries, their line numbers in each trial's `state.jsonl`, and the new ready pod names. |

The exporter checks the earlier pilot and paired results against [the IEEE manuscript source](manuscript/main.tex). Empty recovery fields denote unobserved times in the pilot. Table V uses its recovery status to distinguish unobserved HPA recovery from recovery that the paper does not report for the scripted trials.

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

## Run fresh paired trials

The archived-data rebuild above is the shortest way to verify the reported results. A fresh run produces new measurements. Use Python 3.11 or later, Docker, Minikube and kubectl. Run only on a dedicated, disposable profile named `hpa-readiness`. The recorded configuration used Kubernetes v1.37.0 with four CPUs and 5 GiB RAM.

```sh
minikube start -p hpa-readiness --driver=docker \
  --kubernetes-version=v1.37.0 --cpus=4 --memory=5368709120b --keep-context
```

For the scripted experiment, run the following from the repository root. The entry point passes **40 requests/s** to the archived runner. That runner retains the historical 50 requests/s CLI default used for calibration.

```sh
python3 run_paper.py scripted /tmp/readiness-scripted-repeat
```

Allow the scripted suite to finish before running the HPA suite, so they do not compete for cluster resources.

For HPA, enable Metrics Server on that profile and inspect its deployment:

```sh
minikube -p hpa-readiness addons enable metrics-server
kubectl --context hpa-readiness -n kube-system edit deployment/metrics-server
```

In the Metrics Server container arguments, set `--metric-resolution=15s`, replacing any other value while preserving the other arguments. If a Minikube restart restores a different value, set it again. Wait for the updated deployment and check that the Metrics API returns node data:

```sh
kubectl --context hpa-readiness -n kube-system rollout status deployment/metrics-server --timeout=120s
kubectl --context hpa-readiness top nodes
python3 run_paper.py hpa --preflight-only
python3 run_paper.py hpa /tmp/readiness-hpa-repeat
```

The entry point verifies the Docker node limits and Kubernetes version before starting either suite. For HPA it also checks the Metrics Server argument before calling the archived runner. Each run requires an unused output directory. The HPA runner reads its trial order, burst, and original harness checksums from the archived scripted run.

If a fresh HPA trial fails validation, keep its output and record the failed check. After diagnosing the failure, rerun the full suite into a new directory with `python3 run_paper.py hpa /tmp/readiness-hpa-retry`. Use the six trials from one successful suite for a fresh result. The published archive documents a separate paired retry: the first pair-3 attempt is preserved, and both conditions were repeated in the original order (delayed, then normal). See the [retry record](experiments/readiness/hpa-paired/runs/02/retry.json).

For cleanup, read the namespace from the run's `environment.json`. If the run stopped before writing it, locate the namespace for that run with the first command below. Replace `<run-namespace>` with the exact namespace you confirmed, then delete only that namespace. Stopping the dedicated profile is optional.

```sh
kubectl --context hpa-readiness get namespaces
kubectl --context hpa-readiness delete namespace '<run-namespace>'
minikube stop -p hpa-readiness
```

The named manuscript and local cluster identifiers are part of the archived record.
