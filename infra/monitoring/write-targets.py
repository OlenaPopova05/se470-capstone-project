"""Write Prometheus file discovery targets for M3 or the local M5 inventory."""

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    inventory = parser.add_mutually_exclusive_group()
    inventory.add_argument("--aws-hosts", nargs=5, metavar=("COORDINATOR", "A", "B", "C", "KAFKA"))
    inventory.add_argument("--local-topology", type=Path)
    parser.add_argument("--aws-extra-host", help="Private address of the M5 shard-3 leader")
    args = parser.parse_args()
    if args.aws_extra_host and not args.aws_hosts:
        parser.error("--aws-extra-host requires --aws-hosts")
    local = "host.docker.internal"
    coordinator, host_a, host_b, host_c, kafka = args.aws_hosts or [local] * 5
    replicas = [
        (host_a, "shard-1-leader", 9181, 9181),
        (host_b, "shard-1-follower-1", 9181, 9183),
        (host_c, "shard-1-follower-2", 9181, 9185),
        (host_b, "shard-2-leader", 9182, 9184),
        (host_a, "shard-2-follower-1", 9182, 9182),
        (host_c, "shard-2-follower-2", 9182, 9186),
    ]
    if args.aws_extra_host:
        replicas.extend([
            (args.aws_extra_host, "shard-3-leader", 9183, 9183),
            (host_a, "shard-3-follower-1", 9183, 9183),
            (host_b, "shard-3-follower-2", 9183, 9183),
        ])
    targets = [{"targets": [f"{coordinator}:9180"], "labels": {"component": "coordinator"}}]
    if args.local_topology:
        topology = json.loads(args.local_topology.read_text())
        for shard_id, shard_replicas in topology["shards"].items():
            for spec in shard_replicas:
                targets.append({"targets": [f"{local}:{spec['port'] + 1100}"], "labels": {
                    "component": "replica", "shard_id": shard_id,
                    "replica_id": spec["replica_id"], "role": spec["role"],
                }})
        replicas = []
    for host, replica_id, aws_port, local_port in replicas:
        prefix, shard, role, *_ = replica_id.split("-", 3)
        shard_id = f"{prefix}-{shard}"
        port = aws_port if args.aws_hosts else local_port
        targets.append({"targets": [f"{host}:{port}"], "labels": {
            "component": "replica", "shard_id": shard_id, "replica_id": replica_id, "role": role,
        }})
    args.output.mkdir(parents=True, exist_ok=True)
    broker_target = f"http://{kafka}:9183/health" if args.aws_hosts else f"{kafka}:9092"
    broker_module = "broker_health" if args.aws_hosts else "tcp"
    if args.local_topology:
        broker_target = f"http://{local}:9190/health"
        broker_module = "broker_health"
    for filename, groups in {
        "kvstore.json": targets,
        "kafka.json": [{"targets": [broker_target], "labels": {
            "component": "broker", "probe_module": broker_module,
        }}],
    }.items():
        (args.output / filename).write_text(json.dumps(groups, indent=2) + "\n")


if __name__ == "__main__":
    main()
