"""Shared ordering and integrity checks for replica record states."""

import json
import math
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from kvstore.event import parse_utc_timestamp


class InvalidReplicaState(ValueError):
    """A replica response is not usable as a quorum vote."""


class RecordIntegrityError(ValueError):
    """Two representations of the same event disagree."""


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


def parse_state(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise InvalidReplicaState("Replica state must be an object")
    kind = payload.get("state")
    if kind == "unknown":
        if set(payload) != {"state"}:
            raise InvalidReplicaState("Unknown state must not have version fields")
        return {"state": "unknown"}
    expected = {"state", "version", "timestamp", "event_id"}
    if kind == "active":
        expected.add("value")
    elif kind != "deleted":
        raise InvalidReplicaState("Unknown replica state kind")
    if set(payload) != expected or type(payload.get("version")) is not int or payload["version"] < 1:
        raise InvalidReplicaState("Replica state has invalid fields or version")
    event_id = payload["event_id"]
    try:
        if not isinstance(event_id, str) or str(UUID(event_id)) != event_id:
            raise ValueError("Event ID must be a canonical UUID")
        parse_utc_timestamp(payload["timestamp"])
    except ValueError as error:
        raise InvalidReplicaState(str(error)) from error
    if kind == "active" and not _valid_json(payload["value"]):
        raise InvalidReplicaState("Replica value is not valid JSON")
    return payload


def state_order(state: dict[str, Any]) -> tuple[int, datetime, str]:
    if state["state"] == "unknown":
        return 0, datetime.min.replace(tzinfo=timezone.utc), ""
    return state["version"], parse_utc_timestamp(state["timestamp"]), state["event_id"]


def check_event_integrity(first: dict[str, Any], second: dict[str, Any]) -> None:
    """Check two known states that claim the same event ID."""
    if (state_order(first) != state_order(second)
            or first["state"] != second["state"]
            or json.dumps(first.get("value"), sort_keys=True, allow_nan=False)
            != json.dumps(second.get("value"), sort_keys=True, allow_nan=False)):
        raise RecordIntegrityError("Event identity has conflicting immutable fields")


def newest_state(states: list[dict[str, Any]]) -> dict[str, Any]:
    if not states:
        raise ValueError("At least one state is required")
    by_event_id: dict[str, dict[str, Any]] = {}
    for state in states:
        if state["state"] != "unknown":
            first = by_event_id.setdefault(state["event_id"], state)
            if first is not state:
                check_event_integrity(first, state)
    return max(states, key=state_order)
