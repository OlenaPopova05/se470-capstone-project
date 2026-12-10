"""Read-only operator recommendations from Prometheus and Alertmanager."""

import argparse
import json
import time
from dataclasses import asdict

from kvstore.scaling import (DOWN_SECONDS, INTERVAL, Measurements, MonitoringError, Prometheus, ScalingPolicy,
                             fresh, monitoring_json)


ALERTS = ("StoreReadQuorumUnavailable", "StoreNodeDown", "ReplicationLagHigh", "StoreHighP99")
OPERATIONS = ("READ", "CREATE", "EXISTS", "DELETE")
OUTCOMES = ("success", "rejected", "error")
SIZE_METRICS = ("kvstore_active_keys", "kvstore_tombstones")


class AgentPrometheus(Prometheus):
    def history(self, end, seconds=0):
        observations = super().history(end, seconds)
        query = " or ".join(fresh(f'{metric}{{component="replica",role="leader"}}') for metric in SIZE_METRICS)
        try:
            payload = monitoring_json(self.origin, "/api/v1/query", query=query, time=end)
            if payload.get("status") == "success" and payload["data"]["resultType"] == "vector":
                latest = observations[-1]
                sizes = Measurements(end, [
                    (dict(row["metric"], signal=row["metric"]["__name__"]), row["value"][1])
                    for row in payload["data"]["result"]
                ])
                latest.series.update(sizes.series)
        except MonitoringError:
            # Key distribution is optional diagnostic evidence.
            pass
        return observations


def reading(metrics, signal, **scope):
    points = metrics.points(signal, **scope)
    return points[0][1] if len(points) == 1 else None


def compare_shards(metrics, active, *, settled):
    shards = {}
    for shard in active:
        scope = {"shard_id": shard}
        operations = {}
        for op in OPERATIONS:
            counts = {outcome: reading(metrics, "traffic", **scope, operation=op, outcome=outcome)
                      for outcome in OUTCOMES}
            complete = all(value is not None for value in counts.values())
            p99 = reading(metrics, "p99", **scope, operation=op)
            operations[op] = {
                "requests": sum(counts.values()) if complete else None,
                "errors": counts["error"],
                "successes": counts["success"],
                "p99_ms": round(p99 * 1000, 2) if p99 is not None else None,
            }
        totals = [row["requests"] for row in operations.values()]
        errors = [row["errors"] for row in operations.values()]
        requests = sum(totals) if None not in totals else None
        followers = [labels["replica_id"] for labels, _ in metrics.points("replica", **scope)
                     if labels.get("role") == "follower" and "replica_id" in labels]
        lags = [reading(metrics, "lag", **scope, replica_id=replica) for replica in followers]
        shards[shard] = {
            "operations": operations,
            "requests_per_second": round(requests / 60, 2) if requests is not None else None,
            "error_rate_pct": round(100 * sum(errors) / requests, 2)
            if requests and None not in errors else None,
            "max_follower_lag_seconds": max(lags) if len(lags) == 2 and None not in lags else None,
            "active_keys": reading(metrics, SIZE_METRICS[0], **scope),
            "tombstones": reading(metrics, SIZE_METRICS[1], **scope),
        }
    for op in OPERATIONS:
        counts = [row["operations"][op]["requests"] for row in shards.values()]
        total = sum(counts) if None not in counts else 0
        for row in shards.values():
            operation = row["operations"][op]
            operation["request_share_pct"] = round(100 * operation["requests"] / total, 1) if total else None
    counts = [row["active_keys"] for row in shards.values()]
    total = sum(counts) if None not in counts else 0
    for row in shards.values():
        row["active_key_share_pct"] = round(100 * row["active_keys"] / total, 1) if total and settled else None
    return shards


def concentrated_operations(shards):
    if len(shards) < 2:
        return []
    return [
        {"shard_id": shard, "operation": op, "request_share_pct": stats["request_share_pct"],
         "active_key_share_pct": row["active_key_share_pct"]}
        for shard, row in shards.items() for op, stats in row["operations"].items()
        if stats["requests"] and stats["requests"] >= 100
        and stats["request_share_pct"] is not None and stats["request_share_pct"] >= 150 / len(shards)
    ]


def correlate(metrics, alert, active):
    """Confirm each alert against current observations in its own scope."""
    name = alert["alertname"]
    shard = alert.get("shard_id")
    scope = {"shard_id": shard} if shard else {}
    state = None
    values = {}
    if shard and active and shard not in active:
        return {**alert, "status": "outside_serving_ring", "measurements": values}
    if name == "StoreReadQuorumUnavailable" and shard:
        quorum = reading(metrics, "quorum", **scope)
        values = {"quorum_available": quorum, "ready_replicas": reading(metrics, "ready", **scope)}
        state = quorum == 0 if quorum is not None else None
    elif name == "StoreNodeDown":
        if alert.get("replica_id"):
            up = reading(metrics, "replica", **scope, replica_id=alert["replica_id"])
        elif alert.get("job") == "kafka" or alert.get("component") == "broker":
            up = reading(metrics, "broker")
        elif alert.get("component") == "coordinator":
            up = reading(metrics, "coordinator")
        elif alert.get("instance"):
            up = reading(metrics, "replica", **scope, instance=alert["instance"])
        else:
            up = None
        values = {"healthy": up}
        state = up == 0 if up is not None else None
    elif name == "ReplicationLagHigh" and alert.get("replica_id"):
        scope["replica_id"] = alert["replica_id"]
        lag = reading(metrics, "lag", **scope)
        backlog = reading(metrics, "backlog", **scope)
        values = {"lag_seconds": lag, "backlog": backlog}
        state = lag > 10 and backlog > 0 if lag is not None and backlog is not None else None
    elif name == "StoreHighP99" and shard and alert.get("operation"):
        operation = alert["operation"]
        p99 = reading(metrics, "p99", **scope, operation=operation)
        successes = reading(metrics, "traffic", **scope, operation=operation, outcome="success")
        threshold = reading(metrics, "upper", operation=operation)
        floor = reading(metrics, "floor", operation=operation)
        values = {"p99_ms": round(p99 * 1000, 2) if p99 is not None else None, "successes": successes,
                  "threshold_ms": round(threshold * 1000, 2) if threshold is not None else None, "floor": floor}
        if None not in (p99, successes, threshold, floor) and successes >= floor:
            state = p99 > threshold
    status = "unverified" if state is None else ("confirmed" if state else "recovered")
    return {**alert, "status": status, "measurements": values}


def diagnosis(problem, likely_cause, action, verification):
    return dict(problem=problem, likely_cause=likely_cause, recommended_action=action, verification=verification)


RECOVERY = {
    "StoreReadQuorumUnavailable": (
        "Strict read quorum is unavailable",
        "An unavailable or recovering replica may have removed a required read vote.",
        "Restore the missing replica or allow it to finish replay before changing capacity.",
        "Confirm three ready replicas, quorum availability, and successful READ probes on the affected shard.",
    ),
    "StoreNodeDown": (
        "A required target is unhealthy",
        "The process or its monitoring path may be unavailable.",
        "Check process health and scrape or probe connectivity before changing capacity.",
        "Confirm the target stays up and the affected operation succeeds before reconsidering capacity.",
    ),
    "ReplicationLagHigh": (
        "A follower has unapplied events beyond the lag threshold",
        "Follower consumption or apply throughput may be below the incoming write rate.",
        "Inspect the follower and broker, and check whether its checkpoint is advancing before changing capacity.",
        "Confirm backlog declines, lag returns below the threshold, and the alert clears.",
    ),
}


def analyze(report, shards, alerts):
    for name, recovery in RECOVERY.items():
        confirmed = [alert for alert in alerts if alert["alertname"] == name and alert["status"] == "confirmed"]
        if confirmed:
            scope = sorted({item.get("replica_id") or item.get("shard_id") or item.get("component")
                            or item.get("instance") or "cluster" for item in confirmed})
            report.update(action="hold", reason="Current Prometheus readings confirm an active recovery alert.",
                          **diagnosis(f"{recovery[0]} on {', '.join(scope)}.", *recovery[1:]))
            return
    if any(alert["status"] == "unverified" and alert["alertname"] in RECOVERY for alert in alerts):
        report.update(action="hold", reason="Fresh readings could not confirm or clear an active recovery alert.",
                      **diagnosis("An active recovery alert is unverified.", None,
                                  "Restore the relevant scrape and verify the alert scope before changing capacity.",
                                  "Check that the current quorum, target health or follower lag is available."))
        return
    action, evidence = report["action"], report["evidence"]
    if action == "scale_up":
        shard, op = evidence["shard"], evidence["operation"]
        hot = shards[shard]["operations"][op]["request_share_pct"]
        concentrated = hot is not None and hot >= 150 / len(shards)
        keys = shards[shard]["active_key_share_pct"]
        if concentrated and keys is not None and keys >= 150 / len(shards):
            cause = "The skew in requests and leader key counts may contribute to the latency; measure the effect of moving ownership."
        elif concentrated:
            cause = "Concentrated demand may be contributing to the slow tail; individual hot keys are not identified by these metrics."
        else:
            cause = "A bottleneck in the request path may be raising latency; aggregate shard metrics cannot locate it."
        report.update(**diagnosis(
            f"{op} p99 on {shard} stayed above its scale-out threshold.", cause,
            "Add the eligible shard and compare like-for-like load."
            if not concentrated else "Add the eligible shard and check whether requests follow the moved keys.",
            f"Under comparable {op} demand, verify the new shard serves requests and compare p99, "
            "per-shard traffic share, error rate and replication lag after handoff.",
        ))
        if concentrated:
            report["reason"] += f". {shard} handled {hot:g}% of measured {op} attempts."
        else:
            report["reason"] += ". The p99 window qualifies independently of whether traffic is concentrated."
    elif action == "scale_down":
        report.update(**diagnosis(
            "Measured demand stayed within the two-shard budget.", None,
            "Drain the third shard through the existing handoff before stopping capacity.",
            "Check two serving shards, comparable throughput and p99, and healthy quorum and lag after cleanup.",
        ))
    elif action == "rebalance":
        report.update(**diagnosis(
            "A prepared membership change is waiting for data transfer.", None,
            "Inspect the pending handoff and resume it through the Coordinator.",
            "Verify the target generation, completed transfer, and settled leader key counts after cleanup.",
        ))
    else:
        latency_alerts = [alert for alert in alerts if alert["alertname"] == "StoreHighP99"]
        if any(alert["status"] == "confirmed" for alert in latency_alerts):
            report.update(**diagnosis(
                "Current measurements confirm high p99, but capacity is not eligible to change.", None,
                f"{report['reason']} Inspect per-shard traffic, errors and follower lag before reconsidering capacity.",
                "Confirm any blocker clears and compare p99 and request counts across a full observation window.",
            ))
        elif latency_alerts and all(alert["status"] == "recovered" for alert in latency_alerts):
            report.update(**diagnosis(
                "The latency alerts are below their thresholds in current observations.", None,
                "Continue observing the affected operations.",
                "Verify p99 remains below the threshold with sufficient traffic and the alerts resolve.",
            ))
        elif any(alert["status"] == "unverified" for alert in latency_alerts):
            report.update(**diagnosis(
                "An active latency alert lacks enough current evidence to qualify for scaling.", None,
                "Check the affected operation's p99, successful request count and scrape freshness.",
                "Verify the operation has enough fresh samples to compare p99 with its threshold.",
            ))
        else:
            report.update(**diagnosis(
                report["reason"], None, "Keep the current membership and investigate any reported blocker.",
                "Check that monitoring is complete, quorum is healthy and the relevant signals stay stable.",
            ))


def recommend(prometheus, alertmanager, low_requests_per_minute, end):
    policy = ScalingPolicy(low_requests_per_minute)
    try:
        alerts = monitoring_json(alertmanager, "/api/v2/alerts", active="true", silenced="false",
                                 inhibited="false")
        if not isinstance(alerts, list):
            raise MonitoringError("Alertmanager did not return an alert list")
        observations = prometheus.history(end, DOWN_SECONDS)
    except MonitoringError as error:
        return {"action": "hold", "reason": str(error), "window_seconds": 0, "evidence": {},
                "alerts": [], "alert_diagnostics": [], "shards": {}, "concentrated_operations": [],
                **diagnosis("Monitoring input is unavailable.", None, "Restore read access to monitoring.",
                            "Verify that Prometheus and Alertmanager return current observations.")}
    for observation in observations:
        result = policy.observe(observation)
    report = asdict(result)
    alert_labels = [
        {name: labels[name] for name in ("alertname", "shard_id", "operation", "replica_id",
                                        "instance", "component", "job") if isinstance(labels.get(name), str)}
        for alert in alerts if isinstance(alert, dict)
        for labels in [alert.get("labels", {})]
        if isinstance(labels, dict) and labels.get("alertname") in ALERTS
    ]
    latest = observations[-1]
    active = sorted(labels["shard_id"] for labels, value in latest.points("active") if value == 1)
    report["alerts"] = alert_labels
    report["alert_diagnostics"] = [correlate(latest, labels, active) for labels in alert_labels]
    report["shards"] = compare_shards(latest, active, settled=reading(latest, "phase", phase="idle") == 1)
    report["concentrated_operations"] = concentrated_operations(report["shards"])
    analyze(report, report["shards"], report["alert_diagnostics"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prometheus", default="http://127.0.0.1:9090")
    parser.add_argument("--alertmanager", default="http://127.0.0.1:9093")
    parser.add_argument("--low-requests-per-minute", type=float, required=True)
    args = parser.parse_args()
    end = int(time.time()) // INTERVAL * INTERVAL
    print(json.dumps(recommend(AgentPrometheus(args.prometheus), args.alertmanager, args.low_requests_per_minute, end),
                     indent=2))


if __name__ == "__main__":
    main()
