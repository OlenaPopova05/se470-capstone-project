"""Kafka-first, single-writer mutation path for one shard leader."""

from threading import RLock
from typing import Any

from kvstore.coordinator import APIError, is_json_value
from kvstore.event import MutationEvent
from kvstore.kafka_log import KafkaLog, LogUnavailable
from kvstore.observability import log_event
from kvstore.quorum import check_event_integrity, state_order
from kvstore.sqlite_store import SQLiteReplicaStore


class LeaderWriter:
    def __init__(self, shard_id: str, store: SQLiteReplicaStore, log: KafkaLog) -> None:
        self.shard_id = shard_id
        self.store = store
        self.log = log
        self.topic = f"{shard_id}.events"
        self._lock = RLock()
        self.ready = False

    def _replay_to(self, stop: int) -> None:
        start = self.store.next_offset(self.topic)
        for entry in self.log.read_range(start, stop):
            event = entry.event
            outcome = self.store.apply_event(topic=self.topic, partition=0, offset=entry.offset,
                                   table_name=event.table_name, key=event.key,
                                   operation=event.operation, value=event.value,
                                   version=event.version, timestamp=event.timestamp, event_id=event.event_id)

            log_event("kafka_apply", role="leader", shard_id=self.shard_id, topic=self.topic,
                      partition=0, offset=entry.offset, event_id=event.event_id, outcome=outcome)

    def _publish(self, event: MutationEvent) -> int:
        log_event("kafka_publish_attempt", shard_id=self.shard_id, topic=self.topic, event_id=event.event_id)
        offset = self.log.publish(event)
        log_event("kafka_published", shard_id=self.shard_id, topic=self.topic, partition=0,
                  offset=offset, event_id=event.event_id)
        return offset

    def recover(self) -> None:
        """Replay through a fixed end offset before exposing writes."""
        with self._lock:
            self.ready = False
            start = self.store.next_offset(self.topic)
            low, high = self.log.end_offset()
            if start < low or start > high:
                raise LogUnavailable("Required Kafka history or local checkpoint is unavailable")
            self._replay_to(high)
            pending = self.store.pending_event()
            if pending is not None:
                if pending.shard_id != self.shard_id:
                    raise LogUnavailable("Pending publication belongs to another shard")
                offset = self._publish(pending)
                self._replay_to(offset + 1)
                if self.store.pending_event() is not None:
                    raise LogUnavailable("Pending publication was not reconciled")
            self.ready = True

    def _require_ready(self) -> None:
        if not self.ready:
            raise APIError(503, "service_unavailable", "Leader is recovering or needs reconciliation")

    def _write(self, event: MutationEvent) -> None:
        try:
            self.store.stage_event(event)
            offset = self._publish(event)
            self._replay_to(offset + 1)
            if self.store.pending_event() is not None:
                raise LogUnavailable("Published mutation was not applied")
        except Exception as error:
            # Recovery reuses the staged event ID and version, even across a process restart.
            self.ready = False
            raise APIError(503, "service_unavailable", "Write outcome may be uncertain; leader needs reconciliation") from error

    def create(self, table_name: str, key: str, value: Any) -> dict[str, Any]:
        with self._lock:
            self._require_ready()
            if not is_json_value(value):
                raise APIError(400, "bad_request", "Value must be valid JSON")
            state = self.store.get_state(table_name, key)
            if state["state"] == "active":
                raise APIError(409, "conflict", "Record already exists")
            version = state.get("version", 0) + 1
            self._write(MutationEvent.new(self.shard_id, "PUT", table_name, key, value, version))
            return {"table_name": table_name, "key": key, "value": value}

    def delete(self, table_name: str, key: str) -> None:
        with self._lock:
            self._require_ready()
            state = self.store.get_state(table_name, key)
            self._write(MutationEvent.new(self.shard_id, "DELETE", table_name, key, None,
                                          state.get("version", 0) + 1))

    def transfer(self, table_name: str, key: str, state: dict, *, retire: bool) -> None:
        with self._lock:
            self._require_ready()
            current = self.store.get_state(table_name, key)
            if current.get("event_id") == state["event_id"]:
                check_event_integrity(current, state)
                if not retire:
                    return
            elif retire:
                if current["state"] == "unknown":
                    return
                raise ValueError("Source state changed after cutover")
            elif state_order(current) > state_order(state):
                return
            operation = "RETIRE" if retire else ("DELETE" if state["state"] == "deleted" else "PUT")
            self._write(MutationEvent(1, state["event_id"], self.shard_id, operation, table_name, key,
                                      None if retire else state.get("value"), state["version"],
                                      state["timestamp"]))
