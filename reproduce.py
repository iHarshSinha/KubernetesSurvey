"""Verify the archive and rebuild the recorded results without Kubernetes."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from export_tables import export_tables

ROOT = Path(__file__).resolve().parent
DATA = Path("experiments/readiness")


def verify_manifest(manifest):
    entries = manifest.read_text().splitlines()
    for line in entries:
        expected, name = line.split("  ", 1)
        with (ROOT / name).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != expected:
            raise ValueError(f"Checksum mismatch: {name}")
    return len(entries)


def run(script, *arguments):
    return subprocess.run(
        [sys.executable, str(script), *(str(arg) for arg in arguments)],
        cwd=ROOT, check=True, stdout=subprocess.PIPE,
    ).stdout


def compare(path, expected):
    if path.read_bytes() != expected.read_bytes():
        raise ValueError(f"{path.name} differs from its archived reference")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("reproduced"))
    parser.add_argument("--figure", action="store_true", help="Also rebuild the paper figure (needs Matplotlib and NumPy)")
    args = parser.parse_args()
    count = verify_manifest(ROOT / "SHA256SUMS")
    original = verify_manifest(ROOT / DATA / "reanalysis/original-files.sha256")
    print(f"Verified {count} supplement files and the {original}-file original pilot manifest.")

    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    pilot = output / "pilot-summary.json"
    run(DATA / "analyze.py", DATA / "measured", pilot)
    compare(pilot, ROOT / DATA / "summary.json")

    tables = output / "pilot-reanalysis.md"
    tables.write_bytes(run(DATA / "reanalysis/reanalyze.py", DATA / "measured"))
    compare(tables, ROOT / "expected/pilot-reanalysis.md")

    for label, mode in (("scripted", "paired"), ("hpa", "hpa-paired")):
        group = DATA / mode
        trials = group / "runs/02"
        result = output / f"{label}-summary.json"
        result.write_bytes(run(group / "analyze.py", trials))
        compare(result, ROOT / trials / "summary.json")
        values = json.loads(result.read_text())
        print(f"{label}: matched all {len(values['trials'])} retained trial records.")

    export_tables(ROOT, output)
    for expected_table in sorted((ROOT / "tables").glob("*.csv")):
        compare(output / "tables" / expected_table.name, expected_table)
    print("All six CSV exports match the checked-in copies.")

    if args.figure:
        figure = output / "paired-readiness.pdf"
        run(Path("manuscript/plot_paired.py"), DATA / "paired/runs/02", DATA / "hpa-paired/runs/02", figure)
        identical = figure.read_bytes() == (ROOT / "manuscript/paired-readiness.pdf").read_bytes()
        print("Figure rebuilt." + (" It matches the archived PDF byte for byte." if identical else
                                  " Compare the rendering with the archived PDF; font and PDF libraries can differ."))
    print("Pilot, recovery reanalysis, scripted, and HPA outputs match the archived results.")


if __name__ == "__main__":
    main()
