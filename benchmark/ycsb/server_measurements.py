"""Collect Coordinator Prometheus samples around a YCSB measured phase."""

import json
import math
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen


MATCH = 'component="coordinator",shard_id!=""'
REQUESTS = f"kvstore_requests_total{{{MATCH}}}"
BUCKETS = f'kvstore_request_duration_seconds_bucket{{{MATCH},outcome="success"}}'
COUNT = f'kvstore_request_duration_seconds_count{{{MATCH},outcome="success"}}'
CLIENT_TARGET_MS = {"READ": 200, "INSERT": 250}


def query(origin, expression, **range_params):
    endpoint = "query_range" if range_params else "query"
    url = f"{origin.rstrip('/')}/api/v1/{endpoint}?{urlencode(dict(query=expression, **range_params))}"
    with urlopen(url, timeout=15) as response:
        result = json.load(response)
    if result["status"] != "success":
        raise ValueError(f"Prometheus query failed: {result.get('error')}")
    return result["data"]["result"]


def snapshot(origin):
    return {"requests": query(origin, REQUESTS), "buckets": query(origin, BUCKETS)}


def series_key(sample):
    labels = sample["metric"]
    return labels["shard_id"], labels["operation"], labels.get("outcome"), labels.get("le")


def deltas(before, after):
    old = {series_key(row): float(row["value"][1]) for row in before}
    new = {series_key(row): float(row["value"][1]) for row in after}
    if any(key not in new or new[key] < value for key, value in old.items()):
        raise ValueError("Coordinator series reset or disappeared during measurement")
    return {key: int(value - old.get(key, 0)) for key, value in new.items()}


def percentile(histogram, fraction):
    total = histogram.get(math.inf, 0)
    if not total:
        return None
    target = total * fraction
    previous, lower = 0, 0.0
    for upper, count in sorted(histogram.items()):
        if count >= target:
            if math.isinf(upper):
                return lower
            return lower + (upper - lower) * (target - previous) / (count - previous)
        previous, lower = count, upper
    return None


def summarize_server(before, after):
    result = {}
    for (shard, operation, outcome, _), count in deltas(before["requests"], after["requests"]).items():
        result.setdefault(shard, {}).setdefault(operation, {"outcomes": {}, "seconds": {}})["outcomes"][outcome] = count
    distributions = {}
    for (shard, operation, _, bucket), count in deltas(before["buckets"], after["buckets"]).items():
        distributions.setdefault((shard, operation), {})[float(bucket)] = count
    for (shard, operation), histogram in distributions.items():
        result[shard][operation]["seconds"] = {
            f"p{q}": percentile(histogram, q / 100) for q in (50, 95, 99)
        }
    return result


def collect_windows(origin, start, end):
    # Keep calibration windows completely inside the measured interval.
    if end - start < 65:
        return {"p99": [], "samples": []}
    params = {"start": start + 65, "end": end, "step": 5}
    return {
        "p99": query(origin, f"histogram_quantile(0.99, sum by (le, shard_id, operation) (rate({BUCKETS}[1m])))", **params),
        "samples": query(origin, f"sum by (shard_id, operation) (increase({COUNT}[1m]))", **params),
    }


def write_server_evidence(path: Path, origin, before, start, end, after):
    path.write_text(json.dumps({
        "started_unix": start, "finished_unix": end,
        "before": before, "after": after, "per_shard": summarize_server(before, after),
        "calibration_windows": collect_windows(origin, start, end),
    }, indent=2) + "\n")
