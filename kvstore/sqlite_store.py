"""Durable local state for one replica of one logical shard."""

import json
import sqlite3
from pathlib import Path
from threading import RLock
from typing import Any, Literal
from uuid import UUID

from kvstore.event import MutationEvent


class ReplicaStateError(RuntimeError):
    """A replica database or mutation cannot be used safely."""


class LogGap(ReplicaStateError):
    """The supplied offset skips an unprocessed log entry."""


class VersionConflict(ReplicaStateError):
    """Two different mutations claim the same record version."""


ApplyResult = Literal["applied", "duplicate", "outdated"]


def _json_text(value: Any) -> str:
    try:
        return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError) as error:
        raise ValueError("Value must be valid JSON") from error


class SQLiteReplicaStore:
    """One SQLite file with record state and an atomic Kafka checkpoint."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        existed = self.path.exists()
        if existed and not self.path.is_file():
            raise ReplicaStateError(f"Replica database is not a file: {self.path}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        try:
            self._db = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False, timeout=5)
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
            if self._db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ReplicaStateError("Replica database integrity check failed")
            if existed:
                names = {row[0] for row in self._db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )}
                if not {"records", "checkpoints"}.issubset(names):
                    raise ReplicaStateError("Existing replica database has an incomplete schema")
                self._db.execute(
                    "SELECT table_name, record_key, value_json, version, event_id, is_deleted "
                    "FROM records LIMIT 0"
                )
                self._db.execute(
                    "SELECT topic, partition_id, next_offset FROM checkpoints LIMIT 0"
                )
            else:
                self._db.executescript("""
                    CREATE TABLE records (
                        table_name TEXT NOT NULL,
                        record_key TEXT NOT NULL,
                        value_json TEXT,
                        version INTEGER NOT NULL CHECK (version >= 1),
                        event_id TEXT NOT NULL,
                        is_deleted INTEGER NOT NULL CHECK (is_deleted IN (0, 1)),
                        PRIMARY KEY (table_name, record_key)
                    );
                    CREATE TABLE checkpoints (
                        topic TEXT NOT NULL,
                        partition_id INTEGER NOT NULL,
                        next_offset INTEGER NOT NULL CHECK (next_offset >= 0),
                        PRIMARY KEY (topic, partition_id)
                    );
                """)
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS pending_publication ("
                "id INTEGER PRIMARY KEY CHECK (id = 1), event_id TEXT NOT NULL, payload BLOB NOT NULL)"
            )
            self._db.execute("SELECT event_id, payload FROM pending_publication LIMIT 0")
        except (sqlite3.DatabaseError, OSError) as error:
            if hasattr(self, "_db"):
                self._db.close()
            raise ReplicaStateError(f"Cannot initialize replica database: {self.path}") from error
        except Exception:
            if hasattr(self, "_db"):
                self._db.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def get_state(self, table_name: str, key: str) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute(
                "SELECT value_json, version, event_id, is_deleted FROM records "
                "WHERE table_name=? AND record_key=?",
                (table_name, key),
            ).fetchone()
        if row is None:
            return {"state": "unknown"}
        value_json, version, event_id, is_deleted = row
        if is_deleted:
            return {"state": "deleted", "version": version, "event_id": event_id}
        return {"state": "active", "version": version, "event_id": event_id, "value": json.loads(value_json)}

    def apply_repair(
        self, *, table_name: str, key: str, value: Any, version: int,
        event_id: str, is_deleted: bool,
    ) -> Literal["applied", "ignored"]:
        """Copy a newer state atomically without changing the Kafka checkpoint."""
        if not table_name or not key or type(version) is not int or version < 1 or type(is_deleted) is not bool:
            raise ValueError("Invalid repair identity or version")
        try:
            UUID(event_id)
        except (ValueError, TypeError, AttributeError) as error:
            raise ValueError("Event ID must be a UUID") from error
        if is_deleted and value is not None:
            raise ValueError("Deleted repair must not contain a value")
        value_json = None if is_deleted else _json_text(value)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT value_json, version, event_id, is_deleted FROM records "
                    "WHERE table_name=? AND record_key=?", (table_name, key),
                ).fetchone()
                if row is None or version > row[1]:
                    self._db.execute(
                        "INSERT INTO records (table_name, record_key, value_json, version, event_id, is_deleted) "
                        "VALUES (?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT(table_name, record_key) DO UPDATE SET "
                        "value_json=excluded.value_json, version=excluded.version, "
                        "event_id=excluded.event_id, is_deleted=excluded.is_deleted",
                        (table_name, key, value_json, version, event_id, int(is_deleted)),
                    )
                    result: Literal["applied", "ignored"] = "applied"
                elif version < row[1] or (row[2] == event_id and row[3] == int(is_deleted)
                                             and row[0] == value_json):
                    result = "ignored"
                else:
                    raise VersionConflict(f"Conflicting version {version} for ({table_name}, {key})")
                self._db.execute("COMMIT")
                return result
            except Exception:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def next_offset(self, topic: str, partition: int = 0) -> int:
        with self._lock:
            row = self._db.execute(
                "SELECT next_offset FROM checkpoints WHERE topic=? AND partition_id=?",
                (topic, partition),
            ).fetchone()
        return 0 if row is None else row[0]

    def pending_event(self) -> MutationEvent | None:
        with self._lock:
            row = self._db.execute("SELECT payload FROM pending_publication WHERE id=1").fetchone()
        return MutationEvent.from_bytes(row[0]) if row else None

    def stage_event(self, event: MutationEvent) -> None:
        """Persist the one unresolved publication without changing visible record state."""
        payload = event.to_bytes()
        with self._lock:
            try:
                self._db.execute("BEGIN IMMEDIATE")
                row = self._db.execute("SELECT payload FROM pending_publication WHERE id=1").fetchone()
                if row is not None and row[0] != payload:
                    raise ReplicaStateError("Another publication is unresolved")
                if row is None:
                    self._db.execute(
                        "INSERT INTO pending_publication (id, event_id, payload) VALUES (1, ?, ?)",
                        (event.event_id, payload),
                    )
                self._db.execute("COMMIT")
            except Exception:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def apply_event(
        self,
        *,
        topic: str,
        partition: int,
        offset: int,
        table_name: str,
        key: str,
        operation: Literal["PUT", "DELETE"],
        value: Any,
        version: int,
        event_id: str,
    ) -> ApplyResult:
        """Apply one log entry and its next offset in the same transaction."""
        if not topic or partition < 0 or offset < 0 or not table_name or not key:
            raise ValueError("Invalid log position or record identity")
        if operation not in ("PUT", "DELETE") or operation == "DELETE" and value is not None:
            raise ValueError("Invalid mutation operation or DELETE value")
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError("Version must be a positive integer")
        try:
            UUID(event_id)
        except (ValueError, TypeError, AttributeError) as error:
            raise ValueError("Event ID must be a UUID") from error
        value_json = None if operation == "DELETE" else _json_text(value)
        is_deleted = int(operation == "DELETE")

        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                current_offset = self.next_offset(topic, partition)
                if offset < current_offset:
                    self._db.execute("ROLLBACK")
                    return "duplicate"
                if offset > current_offset:
                    raise LogGap(f"Expected offset {current_offset}, received {offset}")

                row = self._db.execute(
                    "SELECT value_json, version, event_id, is_deleted FROM records "
                    "WHERE table_name=? AND record_key=?",
                    (table_name, key),
                ).fetchone()
                if row is None or version > row[1]:
                    self._db.execute(
                        "INSERT INTO records (table_name, record_key, value_json, version, event_id, is_deleted) "
                        "VALUES (?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT(table_name, record_key) DO UPDATE SET "
                        "value_json=excluded.value_json, version=excluded.version, "
                        "event_id=excluded.event_id, is_deleted=excluded.is_deleted",
                        (table_name, key, value_json, version, event_id, is_deleted),
                    )
                    result: ApplyResult = "applied"
                elif version < row[1]:
                    result = "outdated"
                elif row[2] == event_id and row[3] == is_deleted and row[0] == value_json:
                    result = "duplicate"
                else:
                    raise VersionConflict(f"Conflicting version {version} for ({table_name}, {key})")

                self._db.execute(
                    "INSERT INTO checkpoints (topic, partition_id, next_offset) VALUES (?, ?, ?) "
                    "ON CONFLICT(topic, partition_id) DO UPDATE SET next_offset=excluded.next_offset",
                    (topic, partition, offset + 1),
                )
                self._db.execute("DELETE FROM pending_publication WHERE event_id=?", (event_id,))
                self._db.execute("COMMIT")
                return result
            except Exception:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise
