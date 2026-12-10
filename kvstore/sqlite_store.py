"""Durable local state for one replica of one logical shard."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import RLock
from typing import Any, Literal

from kvstore.event import MutationEvent
from kvstore.quorum import RecordIntegrityError, check_event_integrity, parse_state, state_order


class ReplicaStateError(RuntimeError):
    """A replica database or mutation cannot be used safely."""


class LogGap(ReplicaStateError):
    """The supplied offset skips an unprocessed log entry."""


ApplyResult = Literal["applied", "duplicate", "outdated"]


def _record_state(value: Any, version: int, timestamp: str, event_id: str,
                  is_deleted: bool) -> dict[str, Any]:
    state = {"state": "deleted" if is_deleted else "active", "version": version,
             "timestamp": timestamp, "event_id": event_id}
    if not is_deleted:
        state["value"] = value
    return state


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
                    "SELECT table_name, record_key, value_json, version, timestamp, event_id, is_deleted "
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
                        timestamp TEXT NOT NULL,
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
            self._db.execute("CREATE TABLE IF NOT EXISTS ownership_fence (id INTEGER PRIMARY KEY, state TEXT NOT NULL)")
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS retired_keys (table_name TEXT, record_key TEXT, "
                "PRIMARY KEY (table_name, record_key))"
            )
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

    def key_counts(self) -> tuple[int, int]:
        """Take a read-only WAL snapshot without blocking the writer."""
        with closing(sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True, timeout=1)) as db:
            total, deleted = db.execute(
                "SELECT COUNT(*), COALESCE(SUM(is_deleted), 0) FROM records"
            ).fetchone()
        return total - deleted, deleted

    def snapshot(self, topic: str):
        """Yield a checkpoint followed by rows from the same read transaction."""
        with closing(sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True,
                                    check_same_thread=False)) as db:
            db.execute("BEGIN")
            checkpoint = db.execute(
                "SELECT next_offset FROM checkpoints WHERE topic=? AND partition_id=0", (topic,)
            ).fetchone()
            yield {"next_offset": checkpoint[0] if checkpoint else 0}
            rows = db.execute(
                "SELECT table_name, record_key, value_json, version, timestamp, event_id, is_deleted "
                "FROM records ORDER BY table_name, record_key"
            )
            while batch := rows.fetchmany(128):
                for table, key, value, version, stamp, event_id, deleted in batch:
                    yield {"table_name": table, "key": key,
                           "state": _record_state(None if deleted else json.loads(value),
                                                  version, stamp, event_id, bool(deleted))}

    def load_fence(self) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT state FROM ownership_fence WHERE id=1").fetchone()
            return json.loads(row[0]) if row else None

    def save_fence(self, state: dict) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO ownership_fence VALUES (1, ?)", (json.dumps(state),))

    def get_state(self, table_name: str, key: str) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute(
                "SELECT value_json, version, timestamp, event_id, is_deleted FROM records "
                "WHERE table_name=? AND record_key=?",
                (table_name, key),
            ).fetchone()
        if row is None:
            return {"state": "unknown"}
        value_json, version, timestamp, event_id, is_deleted = row
        value = None if is_deleted else json.loads(value_json)
        return _record_state(value, version, timestamp, event_id, bool(is_deleted))

    def _apply_state(self, table_name: str, key: str, incoming: dict[str, Any]) -> ApplyResult:
        """Compare and store state inside the caller's write transaction."""
        current = self.get_state(table_name, key)
        if current.get("event_id") == incoming["event_id"]:
            check_event_integrity(current, incoming)
            return "duplicate"
        if state_order(incoming) < state_order(current):
            return "outdated"

        is_deleted = incoming["state"] == "deleted"
        value_json = None if is_deleted else json.dumps(
            incoming["value"], allow_nan=False, sort_keys=True, separators=(",", ":")
        )
        self._db.execute(
            "INSERT INTO records (table_name, record_key, value_json, version, timestamp, event_id, is_deleted) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(table_name, record_key) DO UPDATE SET "
            "value_json=excluded.value_json, version=excluded.version, timestamp=excluded.timestamp, "
            "event_id=excluded.event_id, is_deleted=excluded.is_deleted",
            (table_name, key, value_json, incoming["version"], incoming["timestamp"],
             incoming["event_id"], int(is_deleted)),
        )
        return "applied"

    def apply_repair(
        self, *, table_name: str, key: str, value: Any, version: int, timestamp: str,
        event_id: str, is_deleted: bool,
    ) -> Literal["applied", "ignored"]:
        """Copy a newer state atomically without changing the Kafka checkpoint."""
        if not table_name or not key or type(is_deleted) is not bool:
            raise ValueError("Invalid repair identity or deletion flag")
        if is_deleted and value is not None:
            raise ValueError("Deleted repair must not contain a value")
        incoming = parse_state(_record_state(value, version, timestamp, event_id, is_deleted))
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                retired = self._db.execute(
                    "SELECT 1 FROM retired_keys WHERE table_name=? AND record_key=?", (table_name, key)
                ).fetchone()
                result = "outdated" if retired else self._apply_state(table_name, key, incoming)
                self._db.execute("COMMIT")
                return "applied" if result == "applied" else "ignored"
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
        operation: Literal["PUT", "DELETE", "RETIRE"],
        value: Any,
        version: int,
        timestamp: str,
        event_id: str,
    ) -> ApplyResult:
        """Apply one log entry and its next offset in the same transaction."""
        if not topic or partition < 0 or offset < 0 or not table_name or not key:
            raise ValueError("Invalid log position or record identity")
        if operation not in ("PUT", "DELETE", "RETIRE") or operation != "PUT" and value is not None:
            raise ValueError("Invalid mutation operation or DELETE value")
        incoming = parse_state(_record_state(value, version, timestamp, event_id, operation == "DELETE"))

        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                current_offset = self.next_offset(topic, partition)
                if offset < current_offset:
                    self._db.execute("ROLLBACK")
                    return "duplicate"
                if offset > current_offset:
                    raise LogGap(f"Expected offset {current_offset}, received {offset}")

                pending = self._db.execute(
                    "SELECT payload FROM pending_publication WHERE event_id=?", (event_id,)
                ).fetchone()
                if pending:
                    staged = MutationEvent.from_bytes(pending[0])
                    if (staged.topic, staged.table_name, staged.key) != (topic, table_name, key):
                        raise RecordIntegrityError("Event identity has conflicting immutable fields")
                    if staged.operation != operation:
                        raise RecordIntegrityError("Publication has a different operation")
                    check_event_integrity(
                        _record_state(staged.value, staged.version, staged.timestamp, staged.event_id,
                                      staged.operation == "DELETE"),
                        incoming,
                    )
                if operation == "RETIRE":
                    removed = self._db.execute(
                        "DELETE FROM records WHERE table_name=? AND record_key=? AND event_id=? "
                        "AND version=? AND timestamp=?",
                        (table_name, key, event_id, version, timestamp),
                    )
                    if removed.rowcount or self.get_state(table_name, key)["state"] == "unknown":
                        self._db.execute("INSERT OR IGNORE INTO retired_keys VALUES (?, ?)", (table_name, key))
                    result = "applied" if removed.rowcount else "duplicate"
                else:
                    result = self._apply_state(table_name, key, incoming)
                    if result == "applied":
                        self._db.execute("DELETE FROM retired_keys WHERE table_name=? AND record_key=?",
                                         (table_name, key))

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
