"""Rebuild the ACM paper's results from the archived off-node traces."""

import argparse
import json
from pathlib import Path
import shutil
from statistics import median
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from build_results import arrival_data
from build_results import read
from build_results import verify

RESULTS = Path(__file__).resolve().parent
ROOT = RESULTS.parents[1]
DATA = ROOT / "experiments/readiness"
DATA_PATH = DATA.relative_to(ROOT)
ARCHIVES = ("main-scripted", "main-hpa", "delay-sweep", "exploratory")


def unpack(workspace):
    raw = workspace / DATA_PATH
    raw.mkdir(parents=True)
    for name in ("offnode-study-v1-protocol.md", "offnode-study-v1-schedule.json", "offnode-study-v1.sha256"):
        shutil.copyfile(DATA / name, raw / name)
    shutil.copytree(DATA / "offnode-unattended", raw / "offnode-unattended")
    for name in ARCHIVES:
        with tarfile.open(DATA / "offnode-archives" / f"{name}.tar.gz", "r:gz") as archive:
            archive.extractall(workspace, filter="data")
    return raw


def check_secondary(raw, output):
    summary = read(raw / "offnode-unattended/study-summary.json")
    schedule = read(raw / "offnode-study-v1-schedule.json")
    deadline = schedule["standard_trace"]["deadline_s"]
    rate = 40
    scripted = []
    for pair in summary["scripted"]["pairs"]:
        attempt = raw / pair["archive"] / f"pair-{pair['pair']:02}" / "attempt-01"
        mask = {gate: arrival_data(attempt / f"{gate}s", 75, rate, deadline)[2] for gate in (0, 20)}
        scripted.append({f"{start}_{end}": float(100 * (mask[0][start * rate:end * rate].mean()
                                                        - mask[20][start * rate:end * rate].mean()))
                         for start, end in ((15, 45), (0, 75))})
    medians = {key: median(row[key] for row in scripted) for key in scripted[0]}
    verify([round(medians[key], 1) for key in ("15_45", "0_75")] == [54.0, 30.5],
           "The scripted secondary medians differ from the paper.")
    (output / "scripted-secondary.json").write_text(json.dumps(medians, indent=2) + "\n")

    sys.path.insert(0, str(DATA / "hpa-paired"))
    from main_hpa_pair import summarize

    for pair in summary["hpa"]["pairs"]:
        attempt = raw / pair["archive"] / f"attempt-{pair['accepted_attempt']:02}"
        for gate in (0, 20):
            trial = attempt / f"{gate}s"
            rebuilt = summarize(trial, schedule)
            verify(rebuilt == read(trial / "summary.json") == pair["trials"][str(gate)], trial)
    print("Recomputed all 40 HPA trial summaries from stored requests and Metrics API polls.")


def check_diagnostic_pairs(raw, output):
    analyses = (("diagnostic", "analyze_diagnostic_pair.py"),
                ("quota", "analyze_quota_pair.py"))
    for name, script in analyses:
        path = raw / "paired/runs" / f"offnode-{name}-pair-01"
        result = subprocess.check_output([sys.executable, DATA / "paired" / script, path])
        verify(json.loads(result) == read(path / "summary.json"), f"{name} pair summary differs from the archive")
        (output / f"{name}-summary.json").write_bytes(result)
    print("Rebuilt both exploratory pair summaries from client requests and server and kernel telemetry.")


def check_paper_outputs(output, strict_figures):
    with ZipFile(ROOT / "manuscript/acm/ltb2027-acm-source.zip") as paper:
        for csv in sorted(output.glob("*.csv")):
            verify(csv.read_bytes() == (RESULTS / csv.name).read_bytes()
                   == paper.read(f"results/{csv.name}"), csv.name)
        print("All five rebuilt CSVs match the ACM source ZIP byte for byte.")
        for name in ("recovery-timeline.pdf", "readiness-sweep.pdf"):
            expected = paper.read(name)
            verify((RESULTS / name).read_bytes() == expected, f"Checked-in {name} differs from the ACM source ZIP.")
            matches = (output / name).read_bytes() == expected
            verify(matches or not strict_figures, f"Rebuilt {name} differs at the PDF byte level.")
            print(f"{name}: " + ("matches the ACM source ZIP byte for byte" if matches
                                 else "rebuilt; PDF bytes differ from the archived copy"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reproduced/offnode",
                        help="New directory for the rebuilt results.")
    parser.add_argument("--strict-figures", action="store_true", help="Require byte-identical PDF figures.")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(prefix="offnode-traces-") as temporary:
        workspace = Path(temporary)
        raw = unpack(workspace)
        subprocess.run([sys.executable, RESULTS / "build_results.py", "--workspace", workspace,
                        "--output", output], check=True)
        check_secondary(raw, output)
        check_diagnostic_pairs(raw, output)
        check_paper_outputs(output, args.strict_figures)


if __name__ == "__main__":
    main()
