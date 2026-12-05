#!/usr/bin/env python3
"""Run or resume the four-scenario YCSB comparison suite."""

import argparse
import json
import subprocess
import sys
from pathlib import Path


BENCHMARK = Path(__file__).resolve().parent
SCENARIOS = ("insert-only", "read-only", "read-heavy", "balanced")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--milestone", type=int, choices=(2, 3), required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")

    for scenario in SCENARIOS:
        for repeat in range(1, args.repeats + 1):
            directory = (BENCHMARK / "results-comparison" / args.experiment_id /
                         f"m{args.milestone}" / scenario / f"run-{repeat}")
            summary_path = directory / "summary.json"
            if summary_path.exists():
                summary = json.loads(summary_path.read_text())
                environment = json.loads((directory / "environment.json").read_text())
                expected = {"milestone": args.milestone, "scenario": scenario,
                            "repeat": repeat, "experiment_id": args.experiment_id,
                            "coordinator_url": args.url.rstrip("/"), "threads": 4,
                            "record_count": 10_000, "operation_count": 10_000}
                if (summary.get("successful") != 10_000 or summary.get("error_rate") != 0
                        or any(environment.get(key) != value for key, value in expected.items())):
                    raise RuntimeError(f"Existing result is incomplete: {summary_path}")
                print(f"Skipping completed {scenario} run {repeat}", flush=True)
                continue
            if directory.exists():
                raise RuntimeError(f"Incomplete result needs inspection: {directory}")
            command = [sys.executable, str(BENCHMARK / "run_comparison.py"),
                       "--milestone", str(args.milestone), "--url", args.url,
                       "--scenario", scenario, "--repeat", str(repeat),
                       "--experiment-id", args.experiment_id]
            print(f"Running M{args.milestone} {scenario} repeat {repeat}/{args.repeats}", flush=True)
            subprocess.run(command, check=True)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
