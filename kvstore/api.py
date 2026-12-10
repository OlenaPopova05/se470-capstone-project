"""FastAPI transport for the Coordinator's external REST API."""

import asyncio
import hmac
import ipaddress
import os
from contextlib import asynccontextmanager, suppress
from typing import Any

from fastapi import FastAPI, Header, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily

from kvstore.coordinator import APIError, Coordinator
from kvstore.models import (CreateRecordRequest, Record, ReplicaRegistration, ReplicaRegistrationResponse,
                            ShardRegistration, ShardRegistrationResponse, TableDefinition)
from kvstore.topology import ReplicaTopology
from kvstore.rebalance import RebalanceError
from kvstore.observability import ObserveHTTP, RequestMetrics, configure_logging


class CoordinatorMetrics:
    def __init__(self, coordinator: Coordinator):
        self.coordinator = coordinator

    def collect(self):
        service = self.coordinator
        status = service.rebalancer.status()
        active = set(status["active"])
        change = status["change"]
        target = set(change["target"]) if change else active
        inventory = {
            "expected_replicas": GaugeMetricFamily("kvstore_expected_replicas", "Configured replicas", labels=["shard_id"]),
            "ready_replicas": GaugeMetricFamily("kvstore_ready_replicas", "Ready replicas", labels=["shard_id"]),
            "read_quorum_available": GaugeMetricFamily("kvstore_read_quorum_available", "Enough ready replicas for a read", labels=["shard_id"]),
            "leader_ready": GaugeMetricFamily("kvstore_leader_ready", "Leader is ready", labels=["shard_id"]),
        }
        for shard_id, replicas in service.topology.shards.items():
            ready = dict(service.ready_replicas(shard_id))
            inventory["expected_replicas"].add_metric([shard_id], len(replicas))
            inventory["ready_replicas"].add_metric([shard_id], len(ready))
            inventory["read_quorum_available"].add_metric([shard_id], int(len(ready) >= service.read_quorum))
            inventory["leader_ready"].add_metric([shard_id], int(service.topology.leader(shard_id).replica_id in ready))
        yield from inventory.values()
        membership = GaugeMetricFamily("kvstore_shard_active", "Committed shard membership", labels=["shard_id"])
        planned = GaugeMetricFamily("kvstore_shard_target", "Target shard membership", labels=["shard_id"])
        for shard in service.topology.shards:
            membership.add_metric([shard], int(shard in active))
            planned.add_metric([shard], int(shard in target))
        yield membership
        yield planned
        yield GaugeMetricFamily("kvstore_ring_generation", "Committed ring generation", value=status["generation"])
        phases = GaugeMetricFamily("kvstore_migration_phase", "Current migration phase", labels=["phase"])
        phase = change["phase"] if change else "idle"
        if phase == "copy" and not change["progress"] and status["error"]:
            phase = "waiting"
        phases.add_metric([phase], 1)
        yield phases
        if service.repair is not None:
            snapshot = service.repair.snapshot()
            depth = snapshot.pop("queue_depth")
            latency = snapshot.pop("latency_total_seconds")
            outcomes = CounterMetricFamily("kvstore_repair", "Read repair outcomes", labels=["result"])
            for outcome, count in snapshot.items():
                outcomes.add_metric([outcome], count)
            yield outcomes
            yield GaugeMetricFamily("kvstore_repair_queue_depth", "Queued repair jobs", value=depth)
            yield CounterMetricFamily("kvstore_repair_duration_seconds", "Total time spent on repair jobs", value=latency)


def configured_coordinator() -> Coordinator:
    mode = os.getenv("STORAGE_MODE", "single-node")
    if mode != "replicated":
        return Coordinator(mode)
    catalog_path = os.getenv("COORDINATOR_DB_PATH")
    topology_file = os.getenv("REPLICA_TOPOLOGY_FILE")
    if not catalog_path or not topology_file:
        raise ValueError("Replicated mode needs COORDINATOR_DB_PATH and REPLICA_TOPOLOGY_FILE")
    repair_token = os.getenv("REPAIR_SHARED_TOKEN")
    if not repair_token:
        raise ValueError("Replicated mode needs REPAIR_SHARED_TOKEN")
    return Coordinator(mode, catalog_path=catalog_path, topology=ReplicaTopology.from_file(topology_file),
                       read_quorum=int(os.getenv("READ_QUORUM", "3")),
                       repair_queue_capacity=int(os.getenv("REPAIR_QUEUE_CAPACITY", "128")),
                       repair_token=repair_token)


def create_app(coordinator: Coordinator | None = None) -> FastAPI:
    """Create an isolated Coordinator application."""

    service = coordinator if coordinator is not None else configured_coordinator()
    metrics = RequestMetrics()
    configure_logging()
    if service.topology is not None:
        metrics.registry.register(CoordinatorMetrics(service))
        for shard in (*service.topology.shards, ""):
            for operation in ("READ", "CREATE", "EXISTS", "DELETE"):
                for outcome in ("success", "error", "rejected"):
                    metrics.requests.labels(shard, operation, outcome)
        for shard in service.topology.shards:
            for operation in ("READ", "CREATE"):
                metrics.duration.labels(shard, operation, "success")
    network = os.getenv("REBALANCE_CONTROL_NETWORK")
    control_network = ipaddress.IPv4Network(network) if network else None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with metrics.listener():
            async with coordinator_lifecycle():
                yield

    @asynccontextmanager
    async def coordinator_lifecycle():
        task: asyncio.Task[None] | None = None
        if service.mode == "replicated":
            service.rebalancer.start()
            if service.repair is not None:
                service.repair.start()
            async def monitor() -> None:
                while True:
                    await asyncio.to_thread(service.refresh_replica_health)
                    await asyncio.sleep(5)
            task = asyncio.create_task(monitor())
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            service.close()

    app = FastAPI(title="Serverless Key-Value Store API", version="1.1.0", lifespan=lifespan)
    app.add_middleware(ObserveHTTP, metrics=metrics, component="coordinator")
    app.state.metrics = metrics

    @app.exception_handler(APIError)
    async def api_error_handler(request: Request, error: APIError) -> Response:
        if request.method == "HEAD":
            return Response(status_code=error.status)
        return JSONResponse(status_code=error.status, content=error.response())

    @app.post("/tables", status_code=201, response_model=TableDefinition)
    def register_table(definition: TableDefinition) -> dict[str, str]:
        return service.register_table(definition.model_dump())

    @app.post("/internal/shards/register", status_code=201, response_model=ShardRegistrationResponse)
    def register_shard(definition: ShardRegistration, response: Response) -> dict[str, str | int]:
        result = service.register_shard(definition.model_dump(mode="json"))
        if result["status"] == "already_registered":
            response.status_code = 200
        return result

    @app.post("/internal/replicas/register", status_code=201, response_model=ReplicaRegistrationResponse)
    def register_replica(definition: ReplicaRegistration, request: Request, response: Response) -> dict[str, str]:
        peer_ip = request.client.host if request.client else ""
        result = service.register_replica(definition.model_dump(mode="json"), peer_ip)
        if result["status"] == "refreshed":
            response.status_code = 200
        return result

    def require_rebalancer(request: Request, token: str | None):
        peer = request.client.host if request.client else ""
        trusted_control_peer = False
        if peer and control_network is not None:
            with suppress(ValueError):
                trusted_control_peer = ipaddress.IPv4Address(peer) in control_network
        if (service.rebalancer is None
                or not (trusted_control_peer or service.topology.allows_registration(peer))
                or not service.repair_token or not token
                or not hmac.compare_digest(service.repair_token, token)):
            raise APIError(403, "forbidden", "Private Coordinator control access required")
        return service.rebalancer

    @app.get("/internal/rebalance")
    def rebalance_status(request: Request, x_repair_token: str | None = Header(default=None)) -> dict:
        return require_rebalancer(request, x_repair_token).status()

    @app.post("/internal/rebalance", status_code=202)
    def request_rebalance(shards: list[str], request: Request,
                          x_repair_token: str | None = Header(default=None)) -> dict:
        rebalancer = require_rebalancer(request, x_repair_token)
        if service.read_quorum != 3:
            raise APIError(409, "conflict", "Rebalancing requires strict reads")
        try:
            return rebalancer.request(sorted(set(shards)))
        except RebalanceError as error:
            raise APIError(409, "conflict", str(error)) from error

    @app.put("/tables/{table_name}/records/{key}", status_code=201, response_model=Record)
    def create_record(table_name: str, key: str, body: CreateRecordRequest) -> dict[str, Any]:
        return service.create_record(table_name, key, body.model_dump())

    @app.get("/tables/{table_name}/records/{key}", response_model=Record)
    def read_record(table_name: str, key: str) -> dict[str, Any]:
        return service.read_record(table_name, key)

    @app.head("/tables/{table_name}/records/{key}")
    def record_exists(table_name: str, key: str) -> Response:
        return Response(status_code=200 if service.record_exists(table_name, key) else 404)

    @app.delete("/tables/{table_name}/records/{key}", status_code=204)
    def delete_record(table_name: str, key: str) -> Response:
        service.delete_record(table_name, key)
        return Response(status_code=204)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "healthy"}

    @app.get("/version")
    def version() -> dict[str, str]:
        return {"revision": metrics.revision}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        return {"status": "ready"}

    return app


app = create_app()
