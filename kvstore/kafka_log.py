"""Single-partition Kafka transport used by a shard leader."""

import time
from dataclasses import dataclass
from typing import Iterator

from confluent_kafka import Consumer, KafkaException, Producer, TopicPartition

from kvstore.event import MutationEvent


class LogUnavailable(RuntimeError):
    """The broker or required retained history is unavailable."""


class PublicationUncertain(LogUnavailable):
    """The caller cannot conclude whether Kafka accepted this mutation."""


@dataclass(frozen=True)
class LogEntry:
    offset: int
    event: MutationEvent


class KafkaLog:
    def __init__(self, bootstrap_servers: str, shard_id: str, replica_id: str, *, leader: bool) -> None:
        self.topic = f"{shard_id}.events"
        self._consumer_config = {
            "bootstrap.servers": bootstrap_servers,
            "group.id": f"{shard_id}.{replica_id}.replay",
            "enable.auto.commit": False,
            "auto.offset.reset": "error",
        }
        self._producer = Producer({
            "bootstrap.servers": bootstrap_servers,
            "acks": "all",
            "enable.idempotence": True,
            "retries": 10,
            "max.in.flight.requests.per.connection": 5,
            "message.timeout.ms": 30000,
        }) if leader else None

    def end_offset(self) -> tuple[int, int]:
        consumer = Consumer(self._consumer_config)
        try:
            low, high = consumer.get_watermark_offsets(TopicPartition(self.topic, 0), timeout=5,
                                                       cached=False)
            return low, high
        except KafkaException as error:
            raise LogUnavailable("Cannot read Kafka topic offsets") from error
        finally:
            consumer.close()

    def read_range(self, start: int, stop: int) -> Iterator[LogEntry]:
        if start >= stop:
            return
        consumer = Consumer(self._consumer_config)
        try:
            consumer.assign([TopicPartition(self.topic, 0, start)])
            expected = start
            deadline = time.monotonic() + 15
            while expected < stop:
                message = consumer.poll(min(1, max(deadline - time.monotonic(), 0)))
                if message is None:
                    if time.monotonic() >= deadline:
                        raise LogUnavailable("Timed out replaying Kafka history")
                    continue
                if message.error():
                    raise LogUnavailable(f"Kafka replay error: {message.error()}")
                if message.topic() != self.topic or message.partition() != 0 or message.offset() != expected:
                    raise LogUnavailable("Kafka replay returned an unexpected log position")
                try:
                    event = MutationEvent.from_bytes(message.value())
                except ValueError as error:
                    raise LogUnavailable("Invalid mutation in Kafka log") from error
                if event.topic != self.topic or message.key() != event.message_key:
                    raise LogUnavailable("Kafka mutation identity does not match its topic or key")
                yield LogEntry(expected, event)
                expected += 1
                deadline = time.monotonic() + 15
        except KafkaException as error:
            raise LogUnavailable("Cannot replay Kafka history") from error
        finally:
            consumer.close()

    def publish(self, event: MutationEvent, timeout: float = 5.0) -> int:
        if self._producer is None or event.topic != self.topic:
            raise ValueError("Only the owning leader can publish this event")
        result: list[tuple[object, object]] = []

        def delivered(error: object, message: object) -> None:
            result.append((error, message))

        try:
            self._producer.produce(self.topic, key=event.message_key, value=event.to_bytes(),
                                   partition=0, on_delivery=delivered)
        except (BufferError, KafkaException) as error:
            raise PublicationUncertain("Kafka could not queue the write; outcome may be uncertain") from error
        deadline = time.monotonic() + timeout
        while not result and time.monotonic() < deadline:
            self._producer.poll(min(0.1, max(deadline - time.monotonic(), 0)))
        if not result or result[0][0] is not None:
            raise PublicationUncertain("Kafka publication was not confirmed; outcome may be uncertain")
        return result[0][1].offset()

    def close(self) -> None:
        if self._producer is not None:
            self._producer.flush(5)
