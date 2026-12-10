"""Independent Kafka replay and continuous consumption for one follower."""

import logging
from pathlib import Path
from threading import Event

from kvstore.kafka_log import InvalidLogEvent, KafkaLog, LogEntry, LogUnavailable, MissingHistory
from kvstore.observability import log_event
from kvstore.sqlite_store import ReplicaStateError, SQLiteReplicaStore


LOG = logging.getLogger(__name__)


class FollowerConsumer:
    def __init__(self, shard_id: str, store: SQLiteReplicaStore, log: KafkaLog,
                 replica_id: str = "", pause_file: Path | None = None) -> None:
        self.shard_id = shard_id
        self.replica_id = replica_id
        self.pause_file = pause_file
        self.topic = f"{shard_id}.events"
        self.store = store
        self.log = log
        self.ready = False
        self.failure: str | None = None
        self.initial_target: int | None = None

    def _apply(self, entry: LogEntry) -> None:
        event = entry.event
        if event.shard_id != self.shard_id:
            raise InvalidLogEvent("Follower received an event for another shard")
        outcome = self.store.apply_event(topic=self.topic, partition=0, offset=entry.offset,
                               table_name=event.table_name, key=event.key,
                               operation=event.operation, value=event.value,
                               version=event.version, timestamp=event.timestamp, event_id=event.event_id)

        log_event("kafka_apply", role="follower", shard_id=self.shard_id, replica_id=self.replica_id,
                  topic=self.topic, partition=0, offset=entry.offset, event_id=event.event_id, outcome=outcome)

    def catch_up(self, stop_event: Event | None = None) -> None:
        """Reach the Kafka end offset captured at the start of this attempt."""
        self.ready = False
        if self.store.pending_event() is not None:
            raise ReplicaStateError("Follower database contains a leader publication")
        start = self.store.next_offset(self.topic)
        low, high = self.log.end_offset()
        if start < low or start > high:
            raise MissingHistory(f"Required Kafka history is missing: checkpoint={start}, range=[{low}, {high})")
        for entry in self.log.read_range(start, high, stop_event=stop_event):
            self._apply(entry)
        if stop_event is not None and stop_event.is_set():
            return
        if self.store.next_offset(self.topic) != high:
            raise MissingHistory("Follower did not reach its captured Kafka end offset")
        self.initial_target = high
        self.ready = True

    def follow(self, stop_event: Event) -> None:
        """Continue from SQLite, independently of Kafka group committed offsets."""
        start = self.store.next_offset(self.topic)
        low, high = self.log.end_offset()
        if start < low or start > high:
            raise MissingHistory(f"Required Kafka history is missing: checkpoint={start}, range=[{low}, {high})")
        for entry in self.log.stream_from(start, stop_event,
                                          checkpoint=lambda: self.store.next_offset(self.topic)):
            while self.pause_file and self.pause_file.exists():
                if stop_event.wait(0.2):
                    return
            self._apply(entry)

    def run(self, stop_event: Event) -> None:
        while not stop_event.is_set() and self.failure is None:
            try:
                if not self.ready:
                    self.catch_up(stop_event)
                if self.ready and not stop_event.is_set():
                    self.follow(stop_event)
            except (MissingHistory, InvalidLogEvent, ReplicaStateError, ValueError) as error:
                self.ready = False
                self.failure = str(error)
                LOG.error("Follower recovery failed: %s", error)
                return
            except LogUnavailable as error:
                # A temporary broker outage can leave an already-ready follower readable.
                LOG.warning("Follower Kafka retry: %s", error)
                stop_event.wait(1)
            except Exception as error:
                self.ready = False
                self.failure = str(error)
                LOG.exception("Follower stopped after an unexpected error")
                return
