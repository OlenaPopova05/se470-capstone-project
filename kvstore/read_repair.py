"""Bounded, best-effort delivery of version-preserving follower repairs."""

import json
import queue
import time
from dataclasses import dataclass
from threading import Lock, Thread
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


from kvstore.observability import TRACE_HEADER, log_event


@dataclass(frozen=True)
class RepairTask:
    address: str
    table_name: str
    key: str
    state: dict[str, Any]
    trace_id: str | None = None
    shard_id: str = ""
    replica_id: str = ""
    generation: int = 0

    def payload(self) -> dict[str, Any]:
        return {
            "table_name": self.table_name,
            "key": self.key,
            "value": self.state.get("value"),
            "version": self.state["version"],
            "timestamp": self.state["timestamp"],
            "event_id": self.state["event_id"],
            "is_deleted": self.state["state"] == "deleted",
        }


def send_repair(task: RepairTask, token: str) -> str:
    headers = {"Content-Type": "application/json", "X-Repair-Token": token,
               "X-Ownership-Generation": str(task.generation)}
    if task.trace_id:
        headers[TRACE_HEADER] = task.trace_id
    request = Request(
        f"{task.address}/internal/repair",
        data=json.dumps(task.payload(), allow_nan=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urlopen(request, timeout=2) as response:
        body = json.load(response)
        if response.status != 200 or not isinstance(body, dict) or body.get("status") not in ("applied", "ignored"):
            raise ValueError("Invalid repair response")
        return body["status"]


class RepairDispatcher:
    def __init__(self, capacity: int, token: str, sender: Callable[[RepairTask, str], str] = send_repair) -> None:
        if capacity < 1 or not token:
            raise ValueError("Repair capacity and token must be nonempty")
        self._queue: queue.Queue[RepairTask] = queue.Queue(maxsize=capacity)
        self._token = token
        self._sender = sender
        self._worker: Thread | None = None
        self._lock = Lock()
        self._closed = False
        self._counts = {name: 0 for name in ("stale", "scheduled", "applied", "ignored", "failed", "dropped",
                                              "read_conflicts", "repair_conflicts")}
        self._latency_total_seconds = 0.0

    def start(self) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("Repair dispatcher is closed")
            if self._worker is None:
                self._worker = Thread(target=self._run, name="read-repair", daemon=True)
                self._worker.start()

    def enqueue(self, task: RepairTask) -> bool:
        with self._lock:
            self._counts["stale"] += 1
            if self._closed:
                self._counts["dropped"] += 1
                return False
            try:
                self._queue.put_nowait(task)
            except queue.Full:
                self._counts["dropped"] += 1
                log_event("repair_dropped", shard_id=task.shard_id, replica_id=task.replica_id,
                          event_id=task.state["event_id"])
                return False
            self._counts["scheduled"] += 1
            return True

    def snapshot(self) -> dict[str, int | float]:
        with self._lock:
            return {**self._counts, "queue_depth": self._queue.qsize(),
                    "latency_total_seconds": self._latency_total_seconds}

    def record_read_conflict(self) -> None:
        with self._lock:
            self._counts["read_conflicts"] += 1

    def _run(self) -> None:
        while True:
            try:
                task = self._queue.get(timeout=0.1)
            except queue.Empty:
                with self._lock:
                    if self._closed:
                        return
                continue
            start = time.monotonic()
            status = "failed"
            for attempt in range(2):
                try:
                    result = self._sender(task, self._token)
                    if result not in ("applied", "ignored"):
                        raise ValueError("Invalid repair status")
                    status = result
                    break
                except (HTTPError, URLError, OSError, TimeoutError, ValueError) as error:
                    if isinstance(error, HTTPError) and error.code == 409:
                        with self._lock:
                            self._counts["repair_conflicts"] += 1
                    if attempt == 1 or isinstance(error, HTTPError) and error.code in (403, 409):
                        break
                except Exception:
                    break
            log_event("repair_delivery", trace_id=task.trace_id, shard_id=task.shard_id,
                      replica_id=task.replica_id, event_id=task.state["event_id"], outcome=status)
            with self._lock:
                self._counts[status] += 1
                self._latency_total_seconds += time.monotonic() - start
            self._queue.task_done()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            worker = self._worker
        if worker is not None:
            worker.join(timeout=5)
