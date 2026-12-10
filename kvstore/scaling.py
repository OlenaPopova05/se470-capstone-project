"""Read Prometheus measurements and evaluate the M5 scaling policy."""

import json
import math
from collections import defaultdict
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen


INTERVAL = 5
UP_SECONDS = 45
DOWN_SECONDS = 600
MIN_SUCCESSES = 100
UPPER = {"READ": .158, "CREATE": .109}
LOWER = {"READ": .110, "CREATE": .075}
COUNTERS = 'kvstore_requests_total{component="coordinator"}'


def fresh(selector):
    return f"({selector} and (time() - timestamp({selector}) <= 12))"


SIGNALS = {
    "active": fresh("kvstore_shard_active"),
    "target": fresh("kvstore_shard_target"),
    "generation": fresh("kvstore_ring_generation"),
    "phase": fresh("kvstore_migration_phase"),
    "ready": fresh("kvstore_ready_replicas"),
    "leader": fresh("kvstore_leader_ready"),
    "quorum": fresh("kvstore_read_quorum_available"),
    "coordinator": fresh('up{job="kvstore",component="coordinator"}'),
    "broker": fresh('probe_success{job="kafka"}'),
    "replica": fresh('up{job="kvstore",component="replica"}'),
    "lag": fresh("kvstore_replication_lag_seconds"),
    "backlog": fresh("kvstore_replication_backlog_events"),
    "p99": fresh("kvstore:coordinator_p99_seconds"),
    "upper": fresh("kvstore_latency_alert_threshold_seconds"),
    "floor": fresh("kvstore_latency_alert_min_requests"),
    "traffic": (f"(increase({COUNTERS}[1m]) and (count_over_time({COUNTERS}[1m]) >= 10) "
                f"and {fresh(COUNTERS)})"),
    "resets": f"sum(resets({COUNTERS}[1m]))",
}
QUERY = " or ".join(f'label_replace(({expression}), "signal", "{signal}", "", ".*")'
                    for signal, expression in SIGNALS.items())


class MonitoringError(RuntimeError):
    pass


def monitoring_json(origin, path, **params):
    url = urlsplit(origin)
    if (url.scheme not in ("http", "https") or not url.hostname or url.username or url.password
            or url.path not in ("", "/") or url.query or url.fragment):
        raise ValueError("Monitoring endpoints require a fixed HTTP(S) origin")
    query = "?" + urlencode(params) if params else ""
    try:
        with urlopen(f"{origin.rstrip('/')}{path}{query}", timeout=5) as response:
            return json.load(response)
    except (OSError, ValueError) as error:
        raise MonitoringError(f"Cannot read {path} from {url.hostname}") from error


class Measurements:
    def __init__(self, timestamp, series):
        self.timestamp = timestamp
        self.series = defaultdict(list)
        for labels, value in series:
            number = float(value)
            if math.isfinite(number):
                self.series[labels["signal"]].append((labels, number))

    def points(self, signal, **labels):
        return [(keys, value) for keys, value in self.series[signal]
                if all(keys.get(key, "") == expected for key, expected in labels.items())]

    def value(self, signal, **labels):
        points = self.points(signal, **labels)
        if len(points) != 1:
            raise MonitoringError(f"Missing or ambiguous {signal} for {labels}")
        return points[0][1]


class Prometheus:
    def __init__(self, origin):
        self.origin = origin

    def history(self, end, seconds=0):
        payload = monitoring_json(self.origin, "/api/v1/query_range", query=QUERY,
                                  start=end - seconds, end=end, step=INTERVAL)
        if payload.get("status") != "success" or payload.get("data", {}).get("resultType") != "matrix":
            raise MonitoringError("Prometheus did not return a measurement matrix")
        samples = defaultdict(list)
        for series in payload["data"]["result"]:
            for timestamp, value in series["values"]:
                samples[timestamp].append((series["metric"], value))
        return [Measurements(timestamp, samples[timestamp])
                for timestamp in range(end - seconds, end + 1, INTERVAL)]


@dataclass
class Proposal:
    action: str
    reason: str
    evidence: dict
    window_seconds: int = 0


class ScalingPolicy:
    def __init__(self, low_requests_per_minute):
        if not math.isfinite(low_requests_per_minute) or low_requests_per_minute <= 0:
            raise ValueError("Set a measured positive two-shard request budget")
        self.low_requests_per_minute = low_requests_per_minute
        self.reset()

    def reset(self):
        self.last = None
        self.generation = None
        self.high_since = {}
        self.low_since = None

    def observe(self, metrics):
        try:
            return self._observe(metrics)
        except MonitoringError as error:
            self.reset()
            return Proposal("hold", str(error), {})

    def _observe(self, metrics):
        now = metrics.timestamp
        generation = metrics.value("generation")
        if generation != self.generation or self.last is None or now - self.last != INTERVAL:
            self.reset()
        self.generation, self.last = generation, now
        active = sorted(labels["shard_id"] for labels, val in metrics.points("active") if val == 1)
        evidence = {"active_shards": active, "generation": int(generation), "observed_at": now}
        phase = metrics.points("phase")
        if len(phase) != 1 or phase[0][1] != 1 or len(active) not in (2, 3):
            raise MonitoringError("Missing migration phase or serving membership")
        evidence["phase"] = phase[0][0]["phase"]
        if metrics.value("coordinator") != 1 or metrics.value("broker") != 1:
            raise MonitoringError("Coordinator scrape or Kafka health probe failed")
        for shard in active:
            if (metrics.value("quorum", shard_id=shard) != 1 or metrics.value("ready", shard_id=shard) != 3
                    or metrics.value("leader", shard_id=shard) != 1):
                self.reset()
                return Proposal("hold", f"Restore strict read quorum and leader readiness on {shard}", evidence)
            replicas = metrics.points("replica", shard_id=shard)
            if len(replicas) != 3 or any(up != 1 for _, up in replicas):
                raise MonitoringError(f"Expected three healthy replica scrapes on {shard}")
            followers = [labels["replica_id"] for labels, _ in replicas if labels.get("role") == "follower"]
            if len(followers) != 2:
                raise MonitoringError(f"Expected two follower metric targets on {shard}")
            for replica in followers:
                lag = metrics.value("lag", shard_id=shard, replica_id=replica)
                backlog = metrics.value("backlog", shard_id=shard, replica_id=replica)
                if lag > 10 and backlog > 0:
                    self.reset()
                    return Proposal("hold", f"Replication lag is high on {replica}", {**evidence, "lag_seconds": lag})
        for op, threshold in UPPER.items():
            if (metrics.value("upper", operation=op) != threshold
                    or metrics.value("floor", operation=op) != MIN_SUCCESSES):
                raise MonitoringError(f"M4 latency calibration is incorrect for {op}")
        if metrics.value("resets") != 0:
            raise MonitoringError("Coordinator request counter reset in the trailing minute")
        traffic = {}
        for shard in (*active, ""):
            for operation in ("READ", "CREATE", "EXISTS", "DELETE"):
                for outcome in ("error", "success", "rejected"):
                    traffic[shard, operation, outcome] = metrics.value(
                        "traffic", shard_id=shard, operation=operation, outcome=outcome)
        errors = sum(value for (_, _, outcome), value in traffic.items() if outcome == "error")
        evidence["errors_per_minute"] = round(errors, 2)
        if errors > 0:
            self.reset()
            return Proposal("hold", "Coordinator 5xx responses need investigation", evidence)
        if evidence["phase"] != "idle":
            self.reset()
            if evidence["phase"] == "waiting":
                targets = sorted(labels["shard_id"] for labels, val in metrics.points("target") if val == 1)
                evidence["target_shards"] = targets
                if (len(targets) not in (2, 3) or targets == active
                        or any(metrics.value("ready", shard_id=shard) != 3 for shard in targets)):
                    return Proposal("hold", "The target membership is waiting for ready replicas", evidence)
                return Proposal("rebalance", "The ready target membership is waiting for data transfer", evidence)
            return Proposal("hold", "An ownership change is already in progress", evidence)

        eligible = {}
        low_latency = True
        for shard in active:
            for op in UPPER:
                count = traffic[shard, op, "success"]
                if count < MIN_SUCCESSES:
                    if sum(traffic[shard, op, outcome] for outcome in ("error", "success", "rejected")) >= MIN_SUCCESSES:
                        low_latency = False
                    continue
                p99 = metrics.value("p99", shard_id=shard, operation=op)
                low_latency = low_latency and p99 < LOWER[op]
                if p99 > UPPER[op]:
                    eligible[shard, op] = {"shard": shard, "operation": op, "p99_ms": round(p99 * 1000, 2),
                                           "successes": round(count, 2), "threshold_ms": UPPER[op] * 1000}
        self.high_since = {key: self.high_since.get(key, now) for key in eligible}
        for key, start in self.high_since.items():
            if len(active) == 2 and now - start >= UP_SECONDS:
                return Proposal("scale_up", "Sustained p99 pressure on a healthy shard",
                                {**evidence, **eligible[key]}, now - start)
        offered = sum(traffic.values())
        evidence.update(requests_per_minute=round(offered, 2), low_load_budget=self.low_requests_per_minute)
        if len(active) == 3 and offered <= self.low_requests_per_minute and low_latency:
            if self.low_since is None:
                self.low_since = now
            if now - self.low_since >= DOWN_SECONDS:
                return Proposal("scale_down", "All shards stayed within the measured two-shard load budget",
                                {**evidence, "p99_limits_ms": {op: ms * 1000 for op, ms in LOWER.items()}},
                                now - self.low_since)
        else:
            self.low_since = None
        return Proposal("hold", "No scaling window has qualified", evidence)
