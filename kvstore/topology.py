"""Static M3 shard ownership and configured replica identities."""

import ipaddress
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from kvstore.ring import ConsistentHashRing


@dataclass(frozen=True)
class ReplicaSpec:
    shard_id: str
    replica_id: str
    role: Literal["leader", "follower"]
    port: int


class ReplicaTopology:
    def __init__(self, shards: dict[str, tuple[ReplicaSpec, ...]], registration_networks: tuple[str, ...],
                 active_shards: tuple[str, ...] | None = None) -> None:
        if len(shards) < 2:
            raise ValueError("M3 needs at least two logical shards")
        identities: set[str] = set()
        for shard_id, replicas in shards.items():
            if not shard_id or len(replicas) != 3 or sum(replica.role == "leader" for replica in replicas) != 1:
                raise ValueError(f"Shard {shard_id!r} needs one leader and two followers")
            for replica in replicas:
                if (replica.shard_id != shard_id or not isinstance(replica.replica_id, str)
                        or not replica.replica_id or replica.replica_id in identities
                        or replica.role not in ("leader", "follower") or isinstance(replica.port, bool)
                        or not isinstance(replica.port, int) or not 1 <= replica.port <= 65535):
                    raise ValueError(f"Invalid replica configuration for {shard_id!r}")
                identities.add(replica.replica_id)
        if not registration_networks:
            raise ValueError("At least one private registration network is required")
        self.registration_networks = tuple(
            ipaddress.IPv4Network(network, strict=False) for network in registration_networks
        )
        private_ranges = tuple(ipaddress.IPv4Network(cidr) for cidr in (
            "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8",
        ))
        if any(not any(network.subnet_of(private) for private in private_ranges)
               for network in self.registration_networks):
            raise ValueError("Replica registration networks must be private or loopback")
        self.shards = shards
        self.active_shards = tuple(sorted(shards if active_shards is None else active_shards))
        if (len(self.active_shards) < 2 or len(set(self.active_shards)) != len(self.active_shards)
                or not set(self.active_shards) <= shards.keys()):
            raise ValueError("Invalid initial shard membership")
        self.by_id = {replica.replica_id: replica for replicas in shards.values() for replica in replicas}
        self.ring = ConsistentHashRing(self.active_shards)

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "ReplicaTopology":
        if (not {"shards", "registration_networks"} <= value.keys()
                or value.keys() - {"shards", "registration_networks", "active_shards"}
                or not isinstance(value["shards"], dict)):
            raise ValueError("Topology needs shards and registration_networks")
        shards: dict[str, tuple[ReplicaSpec, ...]] = {}
        for shard_id, entries in value["shards"].items():
            if not isinstance(shard_id, str) or not isinstance(entries, list):
                raise ValueError("Invalid shard topology")
            replicas: list[ReplicaSpec] = []
            for entry in entries:
                if not isinstance(entry, dict) or set(entry) != {"replica_id", "role", "port"}:
                    raise ValueError("Replica needs replica_id, role, and port")
                replicas.append(ReplicaSpec(shard_id, entry["replica_id"], entry["role"], entry["port"]))
            shards[shard_id] = tuple(replicas)
        networks = value["registration_networks"]
        if not isinstance(networks, list) or not all(isinstance(item, str) for item in networks):
            raise ValueError("registration_networks must be a list of CIDRs")
        active = value.get("active_shards")
        if active is not None and (not isinstance(active, list) or not all(isinstance(s, str) for s in active)):
            raise ValueError("active_shards must be a list of shard IDs")
        return cls(shards, tuple(networks), tuple(active) if active is not None else None)

    @classmethod
    def from_file(cls, path: str | Path) -> "ReplicaTopology":
        with Path(path).open(encoding="utf-8") as source:
            return cls.from_mapping(json.load(source))

    def owner(self, table_name: str, key: str) -> str:
        return self.ring.owner(table_name, key)

    def leader(self, shard_id: str) -> ReplicaSpec:
        return next(replica for replica in self.shards[shard_id] if replica.role == "leader")

    def allows_registration(self, peer_ip: str) -> bool:
        try:
            address = ipaddress.IPv4Address(peer_ip)
        except ipaddress.AddressValueError:
            return False
        return any(address in network for network in self.registration_networks)
