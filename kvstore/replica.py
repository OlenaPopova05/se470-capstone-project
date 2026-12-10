"""Milestone 3 replica process: local state, registration, and readiness."""

import asyncio
import json
import hmac
import logging
import os
import random
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from threading import Event
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request as URLRequest, urlopen

import uvicorn
from fastapi import FastAPI, Header, Request, Response
from fastapi.responses import JSONResponse

from kvstore.coordinator import APIError, Coordinator
from kvstore.follower import FollowerConsumer
from kvstore.kafka_log import KafkaLog, LogUnavailable
from kvstore.leader import LeaderWriter
from kvstore.models import CreateRecordRequest, Record, RepairRequest, RepairResponse
from kvstore.quorum import RecordIntegrityError
from kvstore.observability import ObserveHTTP, RequestMetrics, configure_logging, log_event
from kvstore.replica_metrics import ReplicaMetrics
from kvstore.replica_transfer import ReplicaTransfer
from kvstore.sqlite_store import SQLiteReplicaStore


LOG = logging.getLogger(__name__)


def registration_delay(interval: float, consecutive_failures: int) -> float:
    """Spread periodic registrations and cap exponential retry delays at 60 seconds."""
    cap = max(60.0, interval)
    exponent = min(max(consecutive_failures - 1, 0), 6)
    base = min(interval * (2 ** exponent), cap)
    return min(base * random.uniform(0.8, 1.2), cap)


def register_replica(
    coordinator_url: str, shard_id: str, replica_id: str, role: str, address: str,
) -> None:
    body = json.dumps({
        "shard_id": shard_id, "replica_id": replica_id, "role": role, "address": address,
    }).encode("utf-8")
    request = URLRequest(
        f"{coordinator_url.rstrip('/')}/internal/replicas/register",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=3) as response:
            if response.status not in (200, 201):
                raise RuntimeError(f"Replica registration returned {response.status}")
    except HTTPError as error:
        raise RuntimeError(f"Coordinator rejected replica registration with {error.code}") from error
    except (URLError, OSError, TimeoutError) as error:
        raise RuntimeError("Could not register replica with Coordinator") from error


class ReplicaService:
    def __init__(self, store: SQLiteReplicaStore, writer: LeaderWriter | None = None,
                 follower: FollowerConsumer | None = None) -> None:
        self.store = store
        self.writer = writer
        self.follower = follower
        self._ready = False

    @property
    def ready(self) -> bool:
        if self.writer is not None:
            return self.writer.ready
        if self.follower is not None:
            return self.follower.ready
        return self._ready

    @ready.setter
    def ready(self, value: bool) -> None:
        self._ready = value


def create_replica_app(
    *,
    shard_id: str,
    replica_id: str,
    role: Literal["leader", "follower"],
    address: str,
    coordinator_url: str,
    db_path: str | Path,
    registration_interval: float = 10.0,
    kafka_bootstrap_servers: str | None = None,
    log: KafkaLog | None = None,
    repair_token: str | None = None,
) -> FastAPI:
    if any(not value.strip() for value in (shard_id, replica_id, address, coordinator_url)):
        raise ValueError("Replica identity, address, and Coordinator URL are required")
    if role not in ("leader", "follower") or registration_interval <= 0:
        raise ValueError("Invalid replica role or registration interval")
    store = SQLiteReplicaStore(db_path)
    event_log = log if log is not None else (KafkaLog(kafka_bootstrap_servers, shard_id, replica_id,
                                                      leader=role == "leader")
                                              if kafka_bootstrap_servers else None)
    writer = LeaderWriter(shard_id, store, event_log) if role == "leader" and event_log else None
    pause_file = os.getenv("FOLLOWER_PAUSE_FILE")
    follower = (FollowerConsumer(shard_id, store, event_log, replica_id,
                                 pause_file=Path(pause_file) if pause_file else None)
                if role == "follower" and event_log else None)
    service = ReplicaService(store, writer, follower)
    transfer = ReplicaTransfer(shard_id, service, writer, event_log, repair_token)
    revision = os.getenv("ARTIFACT_REVISION", "local")
    configure_logging()
    metrics = RequestMetrics()
    samples = ReplicaMetrics(service, role, event_log) if event_log is not None else None
    if samples is not None:
        metrics.registry.register(samples)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with metrics.listener():
            async with replica_lifecycle():
                yield

    @asynccontextmanager
    async def replica_lifecycle():
        async def announce() -> None:
            consecutive_failures = 0
            while True:
                try:
                    await asyncio.to_thread(
                        register_replica, coordinator_url, shard_id, replica_id, role, address,
                    )
                except RuntimeError as error:
                    consecutive_failures += 1
                    LOG.warning("Replica registration retry: %s", error)
                else:
                    consecutive_failures = 0
                await asyncio.sleep(registration_delay(registration_interval, consecutive_failures))

        async def recover_leader() -> None:
            assert writer is not None
            while True:
                if not writer.ready:
                    try:
                        await asyncio.to_thread(writer.recover)
                    except (LogUnavailable, ValueError, RuntimeError) as error:
                        LOG.warning("Leader recovery retry: %s", error)
                await asyncio.sleep(5)

        follower_stop = Event()
        task = asyncio.create_task(announce())
        recovery_task = asyncio.create_task(recover_leader()) if writer is not None else None
        follower_task = asyncio.create_task(asyncio.to_thread(follower.run, follower_stop)) if follower else None
        sample_task = (asyncio.create_task(samples.run(follower_stop))
                       if samples and int(os.getenv("METRICS_PORT", "0")) else None)
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            if recovery_task is not None:
                recovery_task.cancel()
                with suppress(asyncio.CancelledError):
                    await recovery_task
            follower_stop.set()
            if follower_task is not None:
                await follower_task
            if sample_task is not None:
                await sample_task
            if event_log is not None:
                await asyncio.to_thread(event_log.close)
            service.store.close()

    app = FastAPI(title="Replicated Shard API", version="1.1.0", lifespan=lifespan)
    app.include_router(transfer.router())
    app.state.replica_service = service
    app.state.metrics = metrics
    app.add_middleware(ObserveHTTP, metrics=metrics, component="replica",
                       shard_id=shard_id, replica_id=replica_id)

    @app.exception_handler(APIError)
    async def api_error_handler(_request: Request, error: APIError) -> Response:
        return JSONResponse(status_code=error.status, content=error.response())

    @app.get("/internal/replica-records/{table_name}/{key}")
    def read_replica_state(table_name: str, key: str) -> dict[str, Any]:
        Coordinator._check_table_name(table_name)
        Coordinator._check_key(key)
        if not service.ready:
            raise APIError(503, "service_unavailable", "Replica is recovering")
        return service.store.get_state(table_name, key)

    @app.post("/internal/repair", response_model=RepairResponse)
    def repair_record(body: RepairRequest, x_repair_token: str | None = Header(default=None),
                      x_ownership_generation: int | None = Header(default=None)) -> dict[str, str]:
        if role != "follower":
            raise APIError(409, "conflict", "Only a follower accepts Read Repair")
        if not repair_token or not x_repair_token or not hmac.compare_digest(x_repair_token, repair_token):
            raise APIError(403, "forbidden", "Coordinator repair authorization required")
        if not service.ready:
            raise APIError(503, "service_unavailable", "Replica is recovering")
        try:
            with transfer.lock:
                transfer.check_write(body.table_name, body.key, x_ownership_generation, x_repair_token)
                status = service.store.apply_repair(**body.model_dump())
        except RecordIntegrityError as error:
            raise APIError(409, "record_integrity_conflict", str(error)) from error
        except ValueError as error:
            raise APIError(400, "bad_request", str(error)) from error
        log_event("repair_applied", shard_id=shard_id, replica_id=replica_id,
                  event_id=body.event_id, outcome=status)
        return {"status": status}

    @app.put("/internal/records/{table_name}/{key}", status_code=201, response_model=Record)
    def create_record(table_name: str, key: str, body: CreateRecordRequest,
                      x_repair_token: str | None = Header(default=None),
                      x_ownership_generation: int | None = Header(default=None)) -> dict[str, Any]:
        Coordinator._check_table_name(table_name)
        Coordinator._check_key(key)
        if writer is None:
            raise APIError(409, "conflict", "Only a configured shard leader accepts writes")
        with transfer.lock:
            transfer.check_write(table_name, key, x_ownership_generation, x_repair_token)
            return writer.create(table_name, key, body.value)

    @app.delete("/internal/records/{table_name}/{key}", status_code=204)
    def delete_record(table_name: str, key: str, x_repair_token: str | None = Header(default=None),
                      x_ownership_generation: int | None = Header(default=None)) -> Response:
        Coordinator._check_table_name(table_name)
        Coordinator._check_key(key)
        if writer is None:
            raise APIError(409, "conflict", "Only a configured shard leader accepts writes")
        with transfer.lock:
            transfer.check_write(table_name, key, x_ownership_generation, x_repair_token)
            writer.delete(table_name, key)
        return Response(status_code=204)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "healthy"}

    @app.get("/version")
    def version() -> dict[str, str]:
        return {"revision": revision}

    @app.get("/ready")
    def ready(response: Response) -> dict[str, str]:
        if not service.ready:
            response.status_code = 503
            if follower is not None and follower.failure is not None:
                return {"status": "unavailable", "reason": follower.failure}
            return {"status": "recovering"}
        return {"status": "ready"}

    return app


def main() -> None:
    shard_id = os.getenv("SHARD_ID")
    replica_id = os.getenv("REPLICA_ID")
    role = os.getenv("REPLICA_ROLE")
    db_path = os.getenv("REPLICA_DB_PATH")
    if not shard_id or not replica_id or role not in ("leader", "follower") or not db_path:
        raise SystemExit("SHARD_ID, REPLICA_ID, REPLICA_ROLE, and REPLICA_DB_PATH are required")
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8081"))
    address = os.getenv("REPLICA_ADDRESS", f"http://127.0.0.1:{port}")
    coordinator_url = os.getenv("COORDINATOR_URL", "http://127.0.0.1:8080")
    interval = float(os.getenv("REGISTRATION_INTERVAL", "10"))
    kafka_bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS")
    if not kafka_bootstrap_servers:
        raise SystemExit("KAFKA_BOOTSTRAP_SERVERS is required")
    repair_token = os.getenv("REPAIR_SHARED_TOKEN")
    if role == "follower" and not repair_token:
        raise SystemExit("Follower requires REPAIR_SHARED_TOKEN")
    uvicorn.run(
        create_replica_app(
            shard_id=shard_id, replica_id=replica_id, role=role, address=address,
            coordinator_url=coordinator_url, db_path=db_path, registration_interval=interval,
            kafka_bootstrap_servers=kafka_bootstrap_servers,
            repair_token=repair_token,
        ),
        host=host,
        port=port,
        access_log=False,
    )


if __name__ == "__main__":
    main()
