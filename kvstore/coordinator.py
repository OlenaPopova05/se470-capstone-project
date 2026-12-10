"""Coordinator behavior shared by the HTTP handlers and future shard routing."""

import math
import re
import time
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from contextvars import copy_context

from kvstore.catalog import CatalogError, SQLiteTableCatalog, TableAlreadyRegistered
from kvstore.ring import ConsistentHashRing, VIRTUAL_NODES_PER_SHARD
from kvstore.quorum import RecordIntegrityError, newest_state, parse_state, state_order
from kvstore.observability import TRACE_HEADER, log_event, route_to_shard, trace_headers
from kvstore.read_repair import RepairDispatcher, RepairTask
from kvstore.shard_client import HTTPRecordStore, StoreUnavailable
from kvstore.storage import InMemoryRecordStore, RecordAlreadyExists, RecordNotFound, RecordStore
from kvstore.topology import ReplicaTopology
from kvstore.rebalance import RebalanceError, Rebalancer


TABLE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\Z")
RECORD_KEY = re.compile(r"[A-Za-z0-9_-]+\Z")


@dataclass
class RuntimeReplica:
    address: str
    last_registered: float
    healthy: bool = False
    ready: bool = False


def is_json_value(value: Any) -> bool:
    """Exclude non-JSON values such as NaN that a permissive parser may accept."""

    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(is_json_value(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and is_json_value(item) for key, item in value.items())
    return False


class APIError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message

    def response(self) -> dict[str, str]:
        return {"error": self.code, "message": self.message}


class Coordinator:
    def __init__(
        self,
        mode: str = "single-node",
        store: RecordStore | None = None,
        *,
        catalog_path: str | Path | None = None,
        topology: ReplicaTopology | None = None,
        read_quorum: int = 3,
        repair_queue_capacity: int = 128,
        repair_token: str | None = None,
    ) -> None:
        if mode not in {"single-node", "sharded", "replicated"}:
            raise ValueError("STORAGE_MODE must be single-node, sharded, or replicated")
        if mode != "single-node" and store is not None:
            raise ValueError("Only single-node mode can use a local record store")
        if mode == "replicated" and (catalog_path is None or topology is None):
            raise ValueError("Replicated mode requires a catalog path and static topology")
        if read_quorum not in (1, 2, 3) or type(read_quorum) is not int:
            raise ValueError("READ_QUORUM must be 1, 2, or 3")

        self.mode = mode
        self.catalog = SQLiteTableCatalog(catalog_path) if mode == "replicated" else None
        self.tables: dict[str, dict[str, str]] = self.catalog.load() if self.catalog else {}
        self._table_lock = RLock()
        self.store = (store if store is not None else InMemoryRecordStore()) if mode == "single-node" else None
        self.shards: dict[str, str] = {}
        self.topology = topology if mode == "replicated" else None
        self._ring = topology.ring if topology is not None and mode == "replicated" else ConsistentHashRing(())
        self._ring_lock = RLock()
        self._membership_locked = False
        self.replicas: dict[str, RuntimeReplica] = {}
        self._replica_lock = RLock()
        self.registration_ttl_seconds = 30.0
        self.read_quorum = read_quorum
        self._read_rotation: dict[str, int] = {}
        self._read_rotation_lock = RLock()
        self.repair = (RepairDispatcher(repair_queue_capacity, repair_token)
                       if mode == "replicated" and repair_token else None)
        self.repair_token = repair_token
        self.rebalancer = (Rebalancer(self.catalog, self.topology, self.ready_replicas, repair_token)
                           if self.catalog and self.topology else None)

    def close(self) -> None:
        if self.rebalancer is not None:
            self.rebalancer.close()
        if self.repair is not None:
            self.repair.close()
        if self.catalog is not None:
            self.catalog.close()

    @staticmethod
    def _check_table_name(table_name: Any) -> str:
        if not isinstance(table_name, str) or TABLE_NAME.fullmatch(table_name) is None:
            raise APIError(400, "bad_request", "Invalid table name")
        return table_name

    @staticmethod
    def _check_key(key: Any) -> str:
        if not isinstance(key, str) or RECORD_KEY.fullmatch(key) is None:
            raise APIError(400, "bad_request", "Invalid record key")
        return key

    def register_table(self, definition: Any) -> dict[str, str]:
        if not isinstance(definition, dict) or set(definition) != {"table_name", "partition_key"}:
            raise APIError(400, "bad_request", "Expected table_name and partition_key")

        table_name = self._check_table_name(definition["table_name"])
        partition_key = definition["partition_key"]
        if not isinstance(partition_key, str) or not partition_key:
            raise APIError(400, "bad_request", "Invalid partition_key")

        with self._table_lock:
            if table_name in self.tables:
                raise APIError(409, "conflict", "Table already exists")
            if self.catalog is not None:
                try:
                    self.catalog.register(table_name, partition_key)
                except TableAlreadyRegistered:
                    raise APIError(409, "conflict", "Table already exists") from None
                except CatalogError as error:
                    raise APIError(503, "service_unavailable", "Table catalog is unavailable") from error
            self.tables[table_name] = {"partition_key": partition_key}
        return {"table_name": table_name, "partition_key": partition_key}

    def register_replica(self, definition: Any, peer_ip: str) -> dict[str, str]:
        if self.mode != "replicated" or self.topology is None:
            raise APIError(409, "conflict", "Replica registration requires replicated mode")
        if not self.topology.allows_registration(peer_ip):
            raise APIError(403, "forbidden", "Replica registration requires a private peer")
        if not isinstance(definition, dict) or set(definition) != {"shard_id", "replica_id", "role", "address"}:
            raise APIError(400, "bad_request", "Invalid replica registration")
        replica_id = definition["replica_id"]
        spec = self.topology.by_id.get(replica_id) if isinstance(replica_id, str) else None
        if (spec is None or spec.shard_id != definition["shard_id"]
                or spec.role != definition["role"]):
            raise APIError(409, "conflict", "Unknown or conflicting replica identity")
        address = definition["address"]
        if not isinstance(address, str):
            raise APIError(400, "bad_request", "Invalid replica address")
        try:
            parsed = urlsplit(address)
            port = parsed.port
        except ValueError:
            raise APIError(400, "bad_request", "Invalid replica address") from None
        if (parsed.scheme not in {"http", "https"} or parsed.hostname != peer_ip or port != spec.port
                or parsed.username or parsed.password or parsed.path not in {"", "/"}
                or parsed.query or parsed.fragment):
            raise APIError(409, "conflict", "Replica endpoint does not match its configured peer")
        normalized = f"{parsed.scheme.lower()}://{parsed.hostname}:{port}"
        with self._replica_lock:
            previous = self.replicas.get(replica_id)
            if previous is None or previous.address != normalized:
                self.replicas[replica_id] = RuntimeReplica(normalized, time.monotonic())
                status = "registered"
            else:
                previous.last_registered = time.monotonic()
                status = "refreshed"
        return {"shard_id": spec.shard_id, "replica_id": replica_id, "status": status}

    @staticmethod
    def _probe_replica(address: str) -> tuple[bool, bool]:
        try:
            with urlopen(f"{address}/health", timeout=2) as response:
                healthy = response.status == 200
            if not healthy:
                return False, False
        except (HTTPError, URLError, OSError, TimeoutError):
            return False, False
        try:
            with urlopen(f"{address}/ready", timeout=2) as response:
                body = json.load(response)
                ready = response.status == 200 and isinstance(body, dict) and body.get("status") == "ready"
            return True, ready
        except (HTTPError, URLError, OSError, TimeoutError, ValueError):
            return True, False

    def refresh_replica_health(self) -> None:
        if self.mode != "replicated":
            return
        with self._replica_lock:
            targets = [(replica_id, state.address)
                       for replica_id, state in self.replicas.items()]
        for replica_id, address in targets:
            healthy, ready = self._probe_replica(address)
            with self._replica_lock:
                state = self.replicas.get(replica_id)
                if state is not None and state.address == address:
                    fresh = time.monotonic() - state.last_registered <= self.registration_ttl_seconds
                    state.healthy = healthy and fresh
                    state.ready = ready and fresh

    def logical_owner(self, table_name: str, key: str) -> str:
        if self.mode != "replicated" or self.topology is None:
            raise ValueError("Logical owner is available in replicated mode")
        return self.rebalancer.owner(self._check_table_name(table_name), self._check_key(key))

    def ready_replicas(self, shard_id: str) -> list[tuple[str, str]]:
        if self.topology is None:
            return []
        with self._replica_lock:
            return [(spec.replica_id, self.replicas[spec.replica_id].address)
                    for spec in self.topology.shards[shard_id]
                    if spec.replica_id in self.replicas and self.replicas[spec.replica_id].ready]

    @staticmethod
    def _fetch_replica_state(address: str, table_name: str, key: str) -> dict[str, Any]:
        request = Request(f"{address}/internal/replica-records/{table_name}/{key}", headers=trace_headers())
        with urlopen(request, timeout=2) as response:
            if response.status != 200:
                raise ValueError("Replica did not return a state")
            return parse_state(json.load(response))

    def _read_state(self, table_name: Any, key: Any) -> tuple[str, str, dict[str, Any]]:
        table_name = self._check_table_name(table_name)
        key = self._check_key(key)
        with self.rebalancer.route(table_name, key, write=False) as (shard_id, generation):
            return self._read_owned_state(table_name, key, shard_id, generation)

    def _read_owned_state(self, table_name, key, shard_id, generation):
        with self._table_lock:
            if table_name not in self.tables:
                raise APIError(404, "table_not_found", "Table does not exist")
        assert self.topology is not None
        route_to_shard(shard_id)
        eligible = self.ready_replicas(shard_id)
        if len(eligible) < self.read_quorum:
            raise APIError(503, "service_unavailable", "Required read quorum is unavailable")
        with self._read_rotation_lock:
            start = self._read_rotation.get(shard_id, 0) % len(eligible)
            self._read_rotation[shard_id] = start + 1
        selected = [eligible[(start + index) % len(eligible)] for index in range(self.read_quorum)]
        log_event("read_fanout", shard_id=shard_id, replica_ids=[replica_id for replica_id, _ in selected])
        with ThreadPoolExecutor(max_workers=self.read_quorum) as executor:
            futures = [executor.submit(copy_context().run, self._fetch_replica_state, address, table_name, key)
                       for _replica_id, address in selected]
            try:
                states = [future.result() for future in futures]
            except (HTTPError, URLError, OSError, TimeoutError, ValueError) as error:
                raise APIError(503, "service_unavailable", "Required read quorum is unavailable") from error
        try:
            newest = newest_state(states)
        except RecordIntegrityError as error:
            if self.repair is not None:
                self.repair.record_read_conflict()
            raise APIError(503, "service_unavailable", "Conflicting replica event data") from error
        if self.read_quorum > 1 and self.repair is not None and newest["state"] != "unknown":
            winning_order = state_order(newest)
            for (replica_id, address), state in zip(selected, states):
                if (self.topology.by_id[replica_id].role == "follower"
                        and state_order(state) < winning_order):
                    self.repair.enqueue(RepairTask(address, table_name, key, newest, trace_headers().get(TRACE_HEADER),
                                                   shard_id, replica_id, generation))
        return table_name, key, newest

    def register_shard(self, definition: Any) -> dict[str, str | int]:
        if self.mode != "sharded":
            raise APIError(409, "conflict", "Shard registration requires sharded mode")
        if not isinstance(definition, dict) or set(definition) != {"shard_id", "address"}:
            raise APIError(400, "bad_request", "Expected shard_id and address")
        shard_id = definition["shard_id"]
        address = definition["address"]
        if not isinstance(shard_id, str) or not shard_id:
            raise APIError(400, "bad_request", "Invalid shard ID")
        if not isinstance(address, str):
            raise APIError(400, "bad_request", "Invalid shard address")
        try:
            parsed = urlsplit(address)
            parsed.port
        except ValueError:
            raise APIError(400, "bad_request", "Invalid shard address") from None
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password
                or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
            raise APIError(400, "bad_request", "Invalid shard address")
        address = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"

        with self._ring_lock:
            old_address = self.shards.get(shard_id)
            if old_address == address:
                return {"shard_id": shard_id, "status": "already_registered", "virtual_nodes": VIRTUAL_NODES_PER_SHARD}
            if self._membership_locked:
                raise APIError(409, "conflict", "Ring membership is locked")
            if address in self.shards.values():
                raise APIError(409, "conflict", "Shard address is already registered")
            self.shards[shard_id] = address
            self._ring = ConsistentHashRing(self.shards)
            return {"shard_id": shard_id, "status": "registered", "virtual_nodes": VIRTUAL_NODES_PER_SHARD}

    def _record_store(self, table_name: Any, key: Any, *,
                      route: tuple[str, int] | None = None) -> tuple[str, str, RecordStore]:
        table_name = self._check_table_name(table_name)
        key = self._check_key(key)
        with self._table_lock:
            if table_name not in self.tables:
                raise APIError(404, "table_not_found", "Table does not exist")
        if self.store is not None:
            return table_name, key, self.store
        if self.mode == "replicated":
            if route is None or self.topology is None:
                raise APIError(503, "service_unavailable", "Quorum read path is not active yet")
            shard_id, generation = route
            route_to_shard(shard_id)
            leader = self.topology.leader(shard_id)
            addresses = dict(self.ready_replicas(shard_id))
            if leader.replica_id not in addresses:
                raise APIError(503, "service_unavailable", "Shard leader is not ready")
            return table_name, key, HTTPRecordStore(addresses[leader.replica_id], timeout=8,
                                                    generation=generation, token=self.repair_token)
        with self._ring_lock:
            if len(self.shards) < 2:
                raise APIError(503, "service_unavailable", "At least two shards are required")
            shard_id = self._ring.owner(table_name, key)
            route_to_shard(shard_id)
            return table_name, key, HTTPRecordStore(self.shards[shard_id])

    def create_record(self, table_name: Any, key: Any, body: Any) -> dict[str, Any]:
        if self.rebalancer is not None:
            try:
                with self.rebalancer.route(self._check_table_name(table_name), self._check_key(key),
                                           write=True) as route:
                    return self._create_record(table_name, key, body, route)
            except RebalanceError as error:
                raise APIError(503, "service_unavailable", str(error)) from error
        if self.mode == "sharded":
            with self._ring_lock:
                if not self._membership_locked:
                    # Keep registration from changing the ring during the first write.
                    return self._create_record(table_name, key, body)
        return self._create_record(table_name, key, body)

    def _create_record(self, table_name: Any, key: Any, body: Any, route=None) -> dict[str, Any]:
        table_name, key, store = self._record_store(table_name, key, route=route)
        if not isinstance(body, dict) or "value" not in body:
            raise APIError(400, "bad_request", "Expected a JSON object containing value")
        if not is_json_value(body["value"]):
            raise APIError(400, "bad_request", "Value must be valid JSON")
        try:
            value = store.create(table_name, key, body["value"])
        except RecordAlreadyExists:
            if self.mode == "sharded":
                self._membership_locked = True
            raise APIError(409, "conflict", "Record already exists") from None
        except StoreUnavailable as error:
            # A timed-out CREATE may have reached the shard, so do not remap its key.
            if self.mode == "sharded":
                self._membership_locked = True
            raise APIError(503, "service_unavailable", str(error)) from error
        if self.mode == "sharded":
            self._membership_locked = True
        return {"table_name": table_name, "key": key, "value": value}

    def read_record(self, table_name: Any, key: Any) -> dict[str, Any]:
        if self.mode == "replicated":
            table_name, key, state = self._read_state(table_name, key)
            if state["state"] != "active":
                raise APIError(404, "not_found", "Record does not exist")
            return {"table_name": table_name, "key": key, "value": state["value"]}
        table_name, key, store = self._record_store(table_name, key)
        try:
            value = store.read(table_name, key)
        except RecordNotFound:
            raise APIError(404, "not_found", "Record does not exist") from None
        except StoreUnavailable as error:
            raise APIError(503, "service_unavailable", str(error)) from error
        return {"table_name": table_name, "key": key, "value": value}

    def record_exists(self, table_name: Any, key: Any) -> bool:
        if self.mode == "replicated":
            return self._read_state(table_name, key)[2]["state"] == "active"
        table_name, key, store = self._record_store(table_name, key)
        try:
            return store.exists(table_name, key)
        except StoreUnavailable as error:
            raise APIError(503, "service_unavailable", str(error)) from error

    def delete_record(self, table_name: Any, key: Any) -> None:
        if self.rebalancer is not None:
            try:
                with self.rebalancer.route(self._check_table_name(table_name), self._check_key(key),
                                           write=True) as route:
                    self._delete_record(table_name, key, route)
            except RebalanceError as error:
                raise APIError(503, "service_unavailable", str(error)) from error
            return
        self._delete_record(table_name, key)

    def _delete_record(self, table_name, key, route=None):
        table_name, key, store = self._record_store(table_name, key, route=route)
        try:
            store.delete(table_name, key)
        except StoreUnavailable as error:
            raise APIError(503, "service_unavailable", str(error)) from error
