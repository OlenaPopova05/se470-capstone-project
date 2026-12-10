"""Background observations from one replica and its Kafka partition."""

import asyncio
import sqlite3
import time
from datetime import datetime, timezone
from threading import Event

from prometheus_client.core import GaugeMetricFamily

from kvstore.event import parse_utc_timestamp
from kvstore.kafka_log import KafkaLog, LogUnavailable
from kvstore.sqlite_store import SQLiteReplicaStore


def sample_lag(store: SQLiteReplicaStore, log: KafkaLog, stop: Event) -> tuple[float, float]:
    """Offset distance and age of the first unprocessed event in a stable sample."""
    unknown = float("nan")
    start = store.next_offset(log.topic)
    low, high = log.end_offset()
    if not low <= start <= high:
        return unknown, unknown
    if start == high:
        return 0, 0
    entry = next(iter(log.read_range(start, start + 1, stop_event=stop)), None)
    if entry is None or store.next_offset(log.topic) != start:
        return unknown, unknown
    age = (datetime.now(timezone.utc) - parse_utc_timestamp(entry.event.timestamp)).total_seconds()
    return high - start, age if age >= 0 else unknown


class ReplicaMetrics:
    def __init__(self, service, role: str, log: KafkaLog):
        self.service = service
        self.role = role
        self.log = log
        self.sample = (time.monotonic(), float("nan"), float("nan"))

    def refresh(self, stop: Event) -> None:
        try:
            if self.role == "follower":
                first, second = sample_lag(self.service.store, self.log, stop)
            elif self.service.ready:
                first, second = self.service.store.key_counts()
            else:
                first = second = float("nan")
        except (LogUnavailable, ValueError, sqlite3.Error):
            first = second = float("nan")
        self.sample = (time.monotonic(), first, second)

    async def run(self, stop: Event) -> None:
        while not stop.is_set():
            await asyncio.to_thread(self.refresh, stop)
            await asyncio.to_thread(stop.wait, 5)

    def collect(self):
        sampled_at, first, second = self.sample
        if time.monotonic() - sampled_at > 12:
            first = second = float("nan")
        yield GaugeMetricFamily("kvstore_replica_ready", "Replica readiness", value=int(self.service.ready))
        if self.role == "leader":
            if not self.service.ready:
                first = second = float("nan")
            yield GaugeMetricFamily("kvstore_active_keys", "Active keys at the shard leader", value=first)
            yield GaugeMetricFamily("kvstore_tombstones", "Tombstones at the shard leader", value=second)
        else:
            yield GaugeMetricFamily("kvstore_replication_backlog_events", "Unprocessed Kafka offsets", value=first)
            yield GaugeMetricFamily("kvstore_replication_lag_seconds", "Age of the oldest unapplied event", value=second)
