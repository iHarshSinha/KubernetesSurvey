# Main off-node experiment results

All 20 scripted pairs and 20 stock HPA pairs completed under the [frozen protocol](offnode-study-v1-protocol.md). All 80 trials were retained on their first attempts. The counts and primary pair-level bootstrap intervals were rechecked from the archived requests. Effects are medians of the within-pair normal-minus-delayed percentage-point differences.

| Analysis | Complete pairs | Median gap | 95% percentile bootstrap interval |
| --- | ---: | ---: | ---: |
| Scripted, burst seconds [45,75) | 20 | 22.17 pp | 20.58–24.13 pp |
| HPA, full 75-second burst | 20 | 17.20 pp | 14.85–27.58 pp |
| HPA, first 30 seconds after recorded scale action | 20 | 31.58 pp | 28.08–35.75 pp |
| HPA, full burst restricted to pairs where both trials hit their assigned phase | 8 | 16.40 pp | 11.30–27.10 pp |

The scripted gap was positive in every pair, ranging from 17.00 to 30.00 percentage points. An added pod had returned a successful reply before burst second 45 in all 40 scripted trials. These runs reproduce the persistent late-burst gap on two Kubernetes nodes in the same Docker Desktop VM. The separate quota experiment provides exploratory mechanism evidence.

The HPA full-burst gap was positive in every pair, ranging from 5.47 to 44.67 percentage points. Fifteen of 20 normal trials and one of 20 delayed trials met the recovery rule. All 20 pairs had complete action-relative windows in both arms. Both trials met the assigned phase in eight pairs, three early and five late. Keep the full-burst result primary and the phase-matched and action-aligned estimates secondary. These HPA comparisons describe the controller and service together. Changing the observation window leaves the replica trajectory free to vary.

The [archived study summary](offnode-unattended/study-summary.json) links each pair to its raw records and lists all paired differences. The delay sweep is a separate exploratory study.
