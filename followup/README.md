# CPU quota and backlog follow-up

The archive contains all ten quota pairs, the process-CPU pilot, four fixed-replica runs, the frozen backlog model, and its comparison with the archived readiness sweep. To replay the follow-up, run these commands from a checkout on a machine with Python 3.11 or newer. Extraction uses a temporary copy so the baseline harness remains available in the checkout.

```sh
replay_dir=$(mktemp -d)
cp -R experiments "$replay_dir/"
tar -xzf followup/evidence.tar.gz -C "$replay_dir"
tar -xzf experiments/readiness/offnode-archives/delay-sweep.tar.gz -C "$replay_dir"
cd "$replay_dir"
export PYTHONDONTWRITEBYTECODE=1
r=experiments/readiness
cal="$r/paired/runs/offnode-backlog-calibration-20261216"
evaluation="$r/offnode-sweep-model-v1"
(cd "$cal" && shasum -a 256 -c MODEL-SHA256SUMS && shasum -a 256 -c CALIBRATION-SHA256SUMS)
(cd "$evaluation" && shasum -a 256 -c SHA256SUMS)
PYTHONPATH="$r/paired" python3 "$cal/build_backlog_calibration.py" "$cal" > calibration.json
cmp calibration.json "$cal/calibration.json"
PYTHONPATH="$cal" python3 "$evaluation/evaluate_sweep.py" "$cal" "$r/offnode-delay-sweep" --csv sweep.csv > sweep.json
cmp sweep.csv "$evaluation/trials.csv"
cmp sweep.json "$evaluation/results.json"
python3 "$r/run_quota_followup.py" --replay > quota.json
cmp quota.json "$r/offnode-quota-followup-v1/summary.json"
```

The quota effect is the median paired change for arrivals in burst seconds 50–75, with a 95% whole-pair percentile bootstrap interval. The sweep model takes observed Ready timestamps as inputs. Two 40-second-gate trials had no observed recovery by burst end.
