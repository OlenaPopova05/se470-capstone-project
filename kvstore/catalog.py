"""Durable Coordinator table definitions, separate from shard mutation logs."""

import sqlite3
import re
import json
from pathlib import Path
from threading import RLock


class CatalogError(RuntimeError):
    """The table catalog cannot be trusted or written."""


class TableAlreadyRegistered(CatalogError):
    """The table name already has a definition."""


class SQLiteTableCatalog:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        existed = self.path.exists()
        if existed and not self.path.is_file():
            raise CatalogError(f"Table catalog is not a file: {self.path}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        try:
            self._db = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False, timeout=5)
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
            if self._db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise CatalogError("Table catalog integrity check failed")
            if existed:
                exists = self._db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tables'"
                ).fetchone()
                if exists is None:
                    raise CatalogError("Existing table catalog has an incomplete schema")
            else:
                self._db.execute(
                    "CREATE TABLE tables ("
                    "table_name TEXT PRIMARY KEY, partition_key TEXT NOT NULL CHECK (length(partition_key) > 0))"
                )
            self._db.execute("CREATE TABLE IF NOT EXISTS routing (id INTEGER PRIMARY KEY, state TEXT NOT NULL)")
            self.load()
        except (sqlite3.DatabaseError, OSError) as error:
            if hasattr(self, "_db"):
                self._db.close()
            raise CatalogError(f"Cannot initialize table catalog: {self.path}") from error
        except Exception:
            if hasattr(self, "_db"):
                self._db.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def routing(self) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT state FROM routing WHERE id=1").fetchone()
            return json.loads(row[0]) if row else None

    def save_routing(self, state: dict) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO routing VALUES (1, ?)", (json.dumps(state),))

    def load(self) -> dict[str, dict[str, str]]:
        with self._lock:
            try:
                rows = self._db.execute("SELECT table_name, partition_key FROM tables").fetchall()
            except sqlite3.DatabaseError as error:
                raise CatalogError("Cannot read table catalog") from error
        if any(not isinstance(name, str) or re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name) is None
               or not isinstance(key, str) or not key for name, key in rows):
            raise CatalogError("Table catalog contains an invalid definition")
        return {name: {"partition_key": key} for name, key in rows}

    def register(self, table_name: str, partition_key: str) -> None:
        with self._lock:
            try:
                self._db.execute("BEGIN IMMEDIATE")
                self._db.execute(
                    "INSERT INTO tables (table_name, partition_key) VALUES (?, ?)",
                    (table_name, partition_key),
                )
                self._db.execute("COMMIT")
            except sqlite3.IntegrityError as error:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise TableAlreadyRegistered(table_name) from error
            except sqlite3.DatabaseError as error:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise CatalogError("Cannot write table catalog") from error
