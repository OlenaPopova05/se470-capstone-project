"""Write Prometheus file discovery targets for the fixed M3 topology."""

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--aws-hosts", nargs=5, metavar=("COORDINATOR", "A", "B", "C", "KAFKA"))
    args = parser.parse_args()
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
    targets = [{"targets": [f"{coordinator}:9180"], "labels": {"component": "coordinator"}}]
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
    for filename, groups in {
        "kvstore.json": targets,
        "kafka.json": [{"targets": [broker_target], "labels": {
            "component": "broker", "probe_module": broker_module,
        }}],
    }.items():
        (args.output / filename).write_text(json.dumps(groups, indent=2) + "\n")


if __name__ == "__main__":
    main()
