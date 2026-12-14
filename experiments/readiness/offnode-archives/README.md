# Off-node trace archives

Each gzip-compressed tar file preserves the collected files and their original paths under `experiments/readiness/`. The repository's `SHA256SUMS` covers the compressed archives.

| Archive | Contents |
| --- | --- |
| [main-scripted.tar.gz](main-scripted.tar.gz) | All 40 scripted trials in 20 readiness pairs, including the first three two-pair batches. |
| [main-hpa.tar.gz](main-hpa.tar.gz) | All 40 stock CPU HPA trials in 20 pairs. Includes the Metrics API and Kubernetes state polls, launch plans, and trial summaries. |
| [delay-sweep.tar.gz](delay-sweep.tar.gz) | All 25 sweep trials in five blocks, with the run log and sweep summary. |
| [exploratory.tar.gz](exploratory.tar.gz) | Both diagnostic arms and both quota arms, the fixed-replica calibration, and the smoke and timing records. Includes the earlier diagnostic smoke attempt. |

The archives contain client request records, cluster state and events where collected, configuration, validation, and server and kernel telemetry where recorded. A record can be absent when the corresponding runner did not collect it. The main [combined summary](../offnode-unattended/study-summary.json) is available directly in the repository. The main-study coordination lock was transient and is outside the data archive.

The [reproduction command](../../../README.md#reproduce-the-acm-paper-results) handles extraction. For manual inspection, create an empty directory and extract the archive of interest there. The separate exploratory records do not enter the 40 main pairs or the sweep.
