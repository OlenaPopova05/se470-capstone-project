"""Validated wire format for one logical shard mutation."""

import json
import math
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from kvstore.ring import encode_pair


TABLE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\Z")
RECORD_KEY = re.compile(r"[A-Za-z0-9_-]+\Z")
UTC_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)\Z")


def parse_utc_timestamp(timestamp: str) -> datetime:
    if not isinstance(timestamp, str) or not UTC_TIMESTAMP.fullmatch(timestamp):
        raise ValueError("Event timestamp must be an ISO 8601 UTC instant")
    return datetime.fromisoformat(timestamp)


def _valid_json(value: Any) -> bool:
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_valid_json(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _valid_json(item) for key, item in value.items())
    return False


@dataclass(frozen=True)
class MutationEvent:
    schema_version: int
    event_id: str
    shard_id: str
    operation: Literal["PUT", "DELETE", "RETIRE"]
    table_name: str
    key: str
    value: Any
    version: int
    timestamp: str

    @classmethod
    def new(cls, shard_id: str, operation: Literal["PUT", "DELETE"],
            table_name: str, key: str, value: Any, version: int) -> "MutationEvent":
        event = cls(1, str(uuid4()), shard_id, operation, table_name, key, value, version,
                    datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
        event.validate()
        return event

    @classmethod
    def from_bytes(cls, data: bytes) -> "MutationEvent":
        try:
            fields = json.loads(data)
            if not isinstance(fields, dict) or set(fields) != set(cls.__dataclass_fields__):
                raise ValueError("Mutation event has missing or unexpected fields")
            event = cls(**fields)
            event.validate()
            return event
        except (UnicodeError, TypeError, json.JSONDecodeError) as error:
            raise ValueError("Invalid mutation event JSON") from error

    def validate(self) -> None:
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise ValueError("Unsupported mutation schema version")
        try:
            if str(UUID(self.event_id)) != self.event_id:
                raise ValueError("Event ID must be a canonical UUID")
        except (TypeError, AttributeError) as error:
            raise ValueError("Event ID must be a UUID") from error
        if not isinstance(self.shard_id, str) or not self.shard_id:
            raise ValueError("Invalid shard ID")
        if self.operation not in ("PUT", "DELETE", "RETIRE"):
            raise ValueError("Invalid mutation operation")
        if (not isinstance(self.table_name, str) or TABLE_NAME.fullmatch(self.table_name) is None
                or not isinstance(self.key, str) or RECORD_KEY.fullmatch(self.key) is None):
            raise ValueError("Invalid record identity")
        if type(self.version) is not int or self.version < 1:
            raise ValueError("Invalid record version")
        if self.operation in ("DELETE", "RETIRE") and self.value is not None:
            raise ValueError("Deletion and retirement values must be null")
        if not _valid_json(self.value):
            raise ValueError("Invalid JSON value")
        parse_utc_timestamp(self.timestamp)

    @property
    def topic(self) -> str:
        return f"{self.shard_id}.events"

    @property
    def message_key(self) -> bytes:
        return encode_pair(self.table_name, self.key)

    def to_bytes(self) -> bytes:
        self.validate()
        return json.dumps(asdict(self), allow_nan=False, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
