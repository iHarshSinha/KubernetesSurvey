# Result tables and figures for the LTB revision

This bundle uses the [frozen off-node protocol](../../experiments/readiness/offnode-study-v1-protocol.md) and the [main-study](../../experiments/readiness/offnode-unattended/study-summary.json), [sweep](../../experiments/readiness/offnode-archives/delay-sweep.tar.gz), and [exploratory](../../experiments/readiness/offnode-archives/exploratory.tar.gz) archives. The build checks 40 main-study pairs, 25 sweep trials, and one exploratory quota pair against their saved raw request records. It independently rebuilds the main estimates and bootstrap intervals from paired differences.

## Main comparisons

Positive gaps are normal minus delayed on-time success. Confidence intervals are percentile intervals from 20,000 whole-pair bootstrap draws under the frozen procedure. HPA resampling respects the assigned phase groups.

| Comparison | Pairs | Median gap (pp) | 95% confidence interval (pp) |
| --- | ---: | ---: | ---: |
| Scripted, burst seconds 45–75 | 20 | 22.17 | 20.58–24.13 |
| HPA, full burst | 20 | 17.20 | 14.85–27.58 |
| HPA, 30 seconds after recorded action | 20 | 31.58 | 28.08–35.75 |
| HPA, both trials in the assigned phase | 8 | 16.40 | 11.30–27.10 |

An added pod had already replied in every scripted trial before the primary window. In the HPA trials, 15 of 20 normal trials and 1 of 20 delayed trials met the prespecified recovery rule. The two HPA secondary estimates use different request windows or pair eligibility. The full-burst result describes the combined readiness and stock-HPA behavior.

The [main effect table](main-effects.csv) gives the unrounded estimates. The [paired counts](paired-counts.csv) retain exact counts, phase and recovery fields, and first replies. Empty cells indicate fields unavailable or inapplicable to the corresponding mode.

## Readiness-delay sweep

All five blocks used a 105-second burst. The outcome uses arrivals in seconds 75–105. The change column is the median of block-matched changes against the 0-second gate.

| Readiness gate | Median on-time success | Median change (pp) |
| ---: | ---: | ---: |
| 0 s | 98.83% | 0 |
| 5 s | 99.25% | +0.58 |
| 10 s | 98.75% | -0.50 |
| 20 s | 97.75% | -1.17 |
| 40 s | 74.00% | -24.17 |

The 40-second gate reduced on-time success in all five blocks in this later window. The shorter gates gave smaller, mixed changes. The sweep does not estimate the main 75-second burst's earlier primary outcome. [Block counts](sweep-counts.csv) · [Sweep summary](sweep-summary.csv)

## Exploratory quota check

With the 20-second readiness gate in both arms, the in-place starting-pod quota change at second 45 was followed by 1,000 of 1,000 on-time requests in seconds 50–75, compared with 766 of 1,000 under the 350 mCPU control. Report the **23.4-point difference as one exploratory pair**. The table preserves the pre- and post-patch windows. [Quota counts](quota-check.csv)

## Figure captions

**Recovery timeline.** Share of offered requests meeting the 250 ms deadline by five-second burst-arrival cohort. Lines show the per-cohort median across 20 trials per condition. Bands show the middle half of trials. The vertical dotted line marks the scripted scale request and the gray band the scripted primary window. The horizontal dotted lines mark 95% on-time success. HPA recovery was assessed per trial.

**Readiness-delay sweep.** On-time success in the final 30 seconds of the 105-second burst. Gray lines show the five blocks. The blue line shows the median at each delay. Each point in a block represents 1,200 scheduled arrivals. The vertical axis starts at 64%.

## Rebuild

Follow the [repository rebuild instructions](../../README.md#reproduce-the-acm-paper-results). The entry point extracts the original trace files, runs [the result builder](build_results.py), rebuilds the diagnostic and quota summaries, and compares the regenerated outputs with the ACM source ZIP.

The figure build was verified with Matplotlib 3.10.9 and NumPy 2.4.4. The PDFs are sized for an ACM column. The generated CSV files retain unrounded values for typesetting.
