#!/usr/bin/env python3
"""Summarize completed comparison repeats without using historical baselines."""

import argparse
import json
from pathlib import Path
from statistics import median


BENCHMARK = Path(__file__).resolve().parent
SCENARIOS = ("insert-only", "read-only", "read-heavy", "balanced")


def median_range(values, digits=2):
    if len(values) == 1:
        return f"{values[0]:.{digits}f}"
    return (f"{median(values):.{digits}f} "
            f"({min(values):.{digits}f}–{max(values):.{digits}f})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--milestone", type=int, choices=(2, 3), required=True)
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    root = BENCHMARK / "results-comparison" / args.experiment_id / f"m{args.milestone}"
    rows = []
    latency_rows = []
    for scenario in SCENARIOS:
        summaries = []
        for repeat in range(1, args.repeats + 1):
            path = root / scenario / f"run-{repeat}" / "summary.json"
            if path.exists():
                summaries.append(json.loads(path.read_text()))
        if len(summaries) != args.repeats:
            raise RuntimeError(f"{scenario}: expected {args.repeats} complete runs, found {len(summaries)}")
        if any(item["error_rate"] != 0 or item["successful"] != 10_000 for item in summaries):
            raise RuntimeError(f"{scenario}: failed or incomplete operations")
        rows.append(f"| {scenario} | {median_range([item['throughput_ops_s'] for item in summaries])} | 0% |")
        for operation in ("READ", "INSERT"):
            present = [item["latency_ms"][operation] for item in summaries
                       if operation in item["latency_ms"]]
            if not present:
                continue
            if len(present) != args.repeats:
                raise RuntimeError(f"{scenario}: {operation} missing from some runs")
            metrics = [median_range([item[key] for item in present])
                       for key in ("average", "p50", "p95", "p99")]
            latency_rows.append(f"| {scenario} | {operation} | {' | '.join(metrics)} |")

    text = "\n".join([
        f"# M{args.milestone} four-scenario YCSB results",
        "",
        f"Experiment ID: `{args.experiment_id}`. {args.repeats} run(s) per scenario.",
        ("Each number is the single observed value." if args.repeats == 1 else
         "Each number is the median of the runs, with the minimum–maximum range in parentheses."),
        "Preload and warm-up operations are excluded. The old M2/M3 baseline is excluded.",
        "",
        "| Scenario | Throughput (ops/s) | Error rate |",
        "| --- | ---: | ---: |",
        *rows,
        "",
        "| Scenario | Operation | Average (ms) | p50 (ms) | p95 (ms) | p99 (ms) |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
        *latency_rows,
        "",
        "The READ/INSERT proportions in mixed scenarios are probabilities; actual operation counts are in each run's `summary.json`.",
        ("These are single-run observations, so they do not measure run-to-run variability."
         if args.repeats == 1 else
         "The reported percentiles are medians of per-run percentiles, not a pooled latency distribution."),
        "",
    ])
    target = root / "summary.md"
    target.write_text(text)
    print(target)


if __name__ == "__main__":
    main()
