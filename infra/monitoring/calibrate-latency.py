"""Generate Prometheus threshold rules from measured M4 Coordinator windows."""

import argparse
import json
import math
from pathlib import Path

MIN_REQUESTS = 100
HEADROOM = 1.25


def window_values(series):
    return {(item["metric"]["operation"], item["metric"]["shard_id"], timestamp): float(value)
            for item in series for timestamp, value in item["values"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", nargs="+", type=Path, help="Healthy server-measurements.json files")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    peaks = {}
    for path in args.evidence:
        evidence = json.loads(path.read_text())["calibration_windows"]
        samples = window_values(evidence["samples"])
        for key, value in window_values(evidence["p99"]).items():
            operation = key[0]
            # Prometheus increase extrapolates over the window.
            if samples.get(key, 0) >= MIN_REQUESTS and math.isfinite(value) and value > 0:
                peaks[operation] = max(peaks.get(operation, 0), value)
    if not {"READ", "CREATE"} <= peaks.keys():
        parser.error("Need healthy one-minute READ and CREATE windows with at least 100 requests per shard")
    rules = []
    for operation in ("READ", "CREATE"):
        threshold = math.ceil(peaks[operation] * HEADROOM * 1000) / 1000
        labels = {"operation": operation}
        rules += [
            {"record": "kvstore_latency_alert_threshold_seconds", "expr": f"vector({threshold})", "labels": labels},
            {"record": "kvstore_latency_alert_min_requests", "expr": f"vector({MIN_REQUESTS})", "labels": labels},
        ]
        print(f"{operation}: healthy peak p99 {peaks[operation]:.4f}s, threshold {threshold:.3f}s")
    # JSON is a subset of the YAML accepted by Prometheus rule loading.
    args.output.write_text(json.dumps({"groups": [{"name": "latency_calibration", "rules": rules}]}, indent=2) + "\n")


if __name__ == "__main__":
    main()
