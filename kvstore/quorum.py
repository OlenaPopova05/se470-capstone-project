"""Validation and version selection for replica read responses."""

import json
import math
from typing import Any
from uuid import UUID


class InvalidReplicaState(ValueError):
    """A replica response is not usable as a quorum vote."""


class VersionConflict(ValueError):
    """Distinct states claim the same record version."""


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
    expected = {"state", "version", "event_id"}
    if kind == "active":
        expected.add("value")
    elif kind != "deleted":
        raise InvalidReplicaState("Unknown replica state kind")
    if set(payload) != expected or type(payload.get("version")) is not int or payload["version"] < 1:
        raise InvalidReplicaState("Replica state has invalid fields or version")
    event_id = payload["event_id"]
    try:
        if not isinstance(event_id, str) or str(UUID(event_id)) != event_id:
            raise InvalidReplicaState("Replica state has an invalid event ID")
    except (TypeError, ValueError) as error:
        raise InvalidReplicaState("Replica state has an invalid event ID") from error
    if kind == "active" and not _valid_json(payload["value"]):
        raise InvalidReplicaState("Replica value is not valid JSON")
    return payload


def state_version(state: dict[str, Any]) -> int:
    return state.get("version", 0)


def _identity(state: dict[str, Any]) -> tuple[str, str | None, str | None]:
    value = (json.dumps(state["value"], sort_keys=True, separators=(",", ":"), allow_nan=False)
             if state["state"] == "active" else None)
    return state["state"], state.get("event_id"), value


def newest_state(states: list[dict[str, Any]]) -> dict[str, Any]:
    if not states:
        raise ValueError("At least one state is required")
    by_version: dict[int, tuple[str, str | None, str | None]] = {}
    for state in states:
        version = state_version(state)
        identity = _identity(state)
        if version in by_version and by_version[version] != identity:
            raise VersionConflict("Replicas returned conflicting states at the same version")
        by_version[version] = identity
    return max(states, key=state_version)
