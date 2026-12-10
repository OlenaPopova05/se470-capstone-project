"""Private replica endpoints and durable write fences for rebalancing."""

import hmac
import json
from contextlib import closing
from threading import RLock
from typing import Literal

from fastapi import APIRouter, Header
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from kvstore.coordinator import APIError, Coordinator
from kvstore.kafka_log import LogUnavailable
from kvstore.quorum import RecordIntegrityError, parse_state
from kvstore.ring import ConsistentHashRing


class Fence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generation: int = Field(ge=1, strict=True)
    source: list[str]
    target: list[str]
    phase: Literal["copy", "fence", "cleanup"]


class Transfer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generation: int = Field(ge=1, strict=True)
    table_name: str
    key: str
    state: dict


class ReplicaTransfer:
    def __init__(self, shard, service, writer, log, token):
        self.shard = shard
        self.service = service
        self.store = service.store
        self.writer = writer
        self.log = log
        self.token = token
        self.topic = f"{shard}.events"
        self.lock = RLock()
        self.fence = self.store.load_fence()
        if self.fence:
            self._load_rings()

    def _load_rings(self):
        self.source = ConsistentHashRing(self.fence["source"])
        self.target = ConsistentHashRing(self.fence["target"])

    def authorize(self, token):
        if not self.token or not token or not hmac.compare_digest(self.token, token):
            raise APIError(403, "forbidden", "Coordinator authorization required")

    def check_write(self, table, key, generation, token):
        """Called under the same lock as admission and fence installation."""
        if self.fence is None and generation in (None, 0):
            return
        self.authorize(token)
        if self.fence:
            current = self.fence["generation"]
            phase = self.fence["phase"]
            source = self.source.owner(table, key)
            target = self.target.owner(table, key)
            if generation == current - 1 and source == self.shard and (
                phase == "copy" or source == target
            ):
                return
            if generation == current and target == self.shard and phase != "copy":
                return
        raise APIError(503, "service_unavailable", "Replica does not accept this ownership generation")

    def _configure(self, request):
        state = request.model_dump()
        source, target = map(set, (state["source"], state["target"]))
        if (sorted((len(source), len(target))) != [2, 3] or len(source ^ target) != 1
                or self.shard not in source | target):
            raise APIError(400, "bad_request", "Invalid membership transition")
        with self.lock:
            previous = self.fence
            if previous:
                phases = ("copy", "fence", "cleanup")
                if (state["generation"] < previous["generation"] or
                        state["generation"] == previous["generation"] and (
                            state["source"] != previous["source"] or state["target"] != previous["target"]
                            or phases.index(state["phase"]) < phases.index(previous["phase"])
                        )):
                    raise APIError(409, "conflict", "Stale ownership transition")
            if state != previous:
                self.store.save_fence(state)
                self.fence = state
                self._load_rings()

    def _require_ready(self, *, leader=False):
        if not self.service.ready or leader and (self.writer is None or not self.writer.ready):
            raise APIError(503, "service_unavailable", "Replica is not ready for transfer")

    def _selection(self):
        with self.lock:
            if self.fence is None:
                raise APIError(409, "conflict", "Ownership transition is not configured")
            source, target = self.source, self.target
        def moves(table, key):
            return source.owner(table, key) == self.shard and target.owner(table, key) != self.shard
        return moves

    def _apply(self, body, *, retire):
        table = Coordinator._check_table_name(body.table_name)
        key = Coordinator._check_key(body.key)
        with self.lock:
            self._require_ready(leader=True)
            if not self.fence or self.fence["generation"] != body.generation:
                raise APIError(409, "conflict", "Stale ownership generation")
            source, target = self.source.owner(table, key), self.target.owner(table, key)
            phase = self.fence["phase"]
            if (source == target or
                    (retire and (self.shard != source or phase != "cleanup")) or
                    (not retire and (self.shard != target or phase == "cleanup"))):
                raise APIError(409, "conflict", "Transfer does not match the current ownership phase")
            try:
                state = parse_state(body.state)
                if state["state"] == "unknown":
                    raise ValueError("Transfer requires a value or tombstone")
                self.writer.transfer(table, key, state, retire=retire)
            except (RecordIntegrityError, ValueError) as error:
                raise APIError(409, "conflict", str(error)) from error
        return {"status": "ok"}

    @staticmethod
    def stream(rows):
        def encode():
            try:
                for row in rows:
                    yield json.dumps(row, allow_nan=False) + "\n"
                yield '{"end":true}\n'
            finally:
                rows.close()
        return StreamingResponse(encode(), media_type="application/x-ndjson")

    def router(self):
        router = APIRouter(prefix="/internal/rebalance")

        @router.post("/fence")
        def fence(body: Fence, x_repair_token: str | None = Header(default=None)):
            self.authorize(x_repair_token)
            self._configure(body)
            return {"status": "ok"}

        @router.get("/checkpoint")
        def checkpoint(x_repair_token: str | None = Header(default=None)):
            self.authorize(x_repair_token)
            self._require_ready()
            return {"next_offset": self.store.next_offset(self.topic)}

        @router.get("/snapshot")
        def snapshot(x_repair_token: str | None = Header(default=None)):
            self.authorize(x_repair_token)
            self._require_ready(leader=True)
            moves = self._selection()

            def rows():
                with closing(self.store.snapshot(self.topic)) as snapshot:
                    yield next(snapshot)
                    for row in snapshot:
                        if moves(row["table_name"], row["key"]):
                            yield row
            return self.stream(rows())

        @router.get("/events/{start}/{end}")
        def events(start: int, end: int, x_repair_token: str | None = Header(default=None)):
            self.authorize(x_repair_token)
            self._require_ready(leader=True)
            moves = self._selection()
            try:
                low, high = self.log.end_offset()
            except LogUnavailable as error:
                raise APIError(503, "service_unavailable", str(error)) from error
            if not low <= start <= end <= high:
                raise APIError(503, "service_unavailable", "Required source history is unavailable")

            def rows():
                for entry in self.log.read_range(start, end):
                    event = entry.event
                    if event.operation == "RETIRE" or not moves(event.table_name, event.key):
                        continue
                    state = {"state": "deleted" if event.operation == "DELETE" else "active",
                             "version": event.version, "timestamp": event.timestamp, "event_id": event.event_id}
                    if event.operation == "PUT":
                        state["value"] = event.value
                    yield {"table_name": event.table_name, "key": event.key, "state": state}
            return self.stream(rows())

        @router.get("/state/{table}/{key}")
        def state(table: str, key: str, x_repair_token: str | None = Header(default=None)):
            self.authorize(x_repair_token)
            self._require_ready()
            return self.store.get_state(table, key)

        @router.post("/import")
        def import_state(body: Transfer, x_repair_token: str | None = Header(default=None)):
            self.authorize(x_repair_token)
            return self._apply(body, retire=False)

        @router.post("/retire")
        def retire_state(body: Transfer, x_repair_token: str | None = Header(default=None)):
            self.authorize(x_repair_token)
            return self._apply(body, retire=True)

        return router
