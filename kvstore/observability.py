"""HTTP metrics and structured request correlation for the replicated store."""

import asyncio
import json
import logging
import os
import re
import sys
import time
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from prometheus_client import CollectorRegistry, Counter, Histogram, Info, start_http_server

TRACE_HEADER = "X-Trace-ID"
TRACE_ID = re.compile(r"[a-fA-F0-9]{32}")
LOGGER = logging.getLogger("kvstore.events")
RECORD_METHODS = {"GET": "READ", "HEAD": "EXISTS", "PUT": "CREATE", "DELETE": "DELETE"}
RECORD_ROUTES = {
    "/tables/{table_name}/records/{key}", "/internal/records/{table_name}/{key}",
    "/internal/replica-records/{table_name}/{key}",
}


@dataclass
class RequestTrace:
    trace_id: str
    shard_id: str = ""


current_trace: ContextVar[RequestTrace | None] = ContextVar("current_trace", default=None)


def trace_headers() -> dict[str, str]:
    trace = current_trace.get()
    return {TRACE_HEADER: trace.trace_id} if trace else {}


def route_to_shard(shard_id: str) -> None:
    if trace := current_trace.get():
        trace.shard_id = shard_id


def configure_logging(stream=None) -> None:
    if not LOGGER.handlers:
        LOGGER.addHandler(logging.StreamHandler(stream if stream is not None else sys.stdout))
        LOGGER.setLevel(logging.INFO)
        LOGGER.propagate = False


def log_event(event: str, **fields) -> None:
    if not LOGGER.isEnabledFor(logging.INFO):
        return
    trace = current_trace.get()
    record = {"timestamp": datetime.now(timezone.utc).isoformat(), "event": event}
    if trace:
        record["trace_id"] = trace.trace_id
    record.update(fields)
    LOGGER.info(json.dumps(record, separators=(",", ":")))


class RequestMetrics:
    def __init__(self):
        self.registry = CollectorRegistry()
        self.revision = os.getenv("ARTIFACT_REVISION", "local")
        Info("kvstore_build", "Running artifact revision", registry=self.registry).info({"revision": self.revision})
        labels = ("shard_id", "operation", "outcome")
        self.requests = Counter("kvstore_requests_total", "Completed HTTP operations",
                                labels, registry=self.registry)
        self.duration = Histogram(
            "kvstore_request_duration_seconds", "HTTP operation duration",
            labels, buckets=(.001, .0025, .005, .01, .015, .02, .03, .04, .05, .075,
                             .1, .125, .15, .2, .25, .5, 1, 2, 5, 10),
            registry=self.registry,
        )

    @asynccontextmanager
    async def listener(self):
        port = int(os.getenv("METRICS_PORT", "0"))
        if not port:
            yield
            return
        server, thread = start_http_server(port, addr=os.getenv("METRICS_HOST", "127.0.0.1"),
                                          registry=self.registry)
        try:
            yield
        finally:
            await asyncio.to_thread(server.shutdown)
            server.server_close()
            thread.join()


class ObserveHTTP:
    """Read matched route templates after dispatch, including validation failures."""

    def __init__(self, app, metrics: RequestMetrics, component: str, shard_id="", replica_id=""):
        self.app = app
        self.metrics = metrics
        self.component = component
        self.shard_id = shard_id
        self.replica_id = replica_id

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        supplied = next((value.decode("latin-1") for key, value in scope["headers"]
                         if key == b"x-trace-id"), "")
        trace = RequestTrace(supplied.lower() if TRACE_ID.fullmatch(supplied) else uuid4().hex,
                             self.shard_id)
        token = current_trace.set(trace)
        start = time.monotonic()
        status = 500

        async def send_with_trace(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message = {**message, "headers": [*message.get("headers", ()),
                                                  (b"x-trace-id", trace.trace_id.encode("ascii"))]}
            await send(message)

        try:
            await self.app(scope, receive, send_with_trace)
        finally:
            try:
                route = getattr(scope.get("route"), "path", "")
                operation = RECORD_METHODS.get(scope["method"]) if route in RECORD_ROUTES else None
                if route == "/internal/repair":
                    operation = "REPAIR"
                if operation:
                    elapsed = time.monotonic() - start
                    outcome = ("error" if status >= 500 else
                               "success" if status < 300 or operation in {"READ", "EXISTS"} and status == 404
                               else "rejected")
                    labels = (trace.shard_id, operation, outcome)
                    self.metrics.requests.labels(*labels).inc()
                    self.metrics.duration.labels(*labels).observe(elapsed)
                    log_event("http_request", component=self.component, replica_id=self.replica_id,
                              shard_id=trace.shard_id, operation=operation, status=status,
                              duration_seconds=round(elapsed, 6))
            finally:
                current_trace.reset(token)
