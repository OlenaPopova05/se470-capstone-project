"""Measure contract-correct READ and CREATE attempts from outside the Coordinator."""

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from kvstore.topology import ReplicaTopology


def matches_contract(url, method, expected, value=None):
    request = Request(url, method=method, headers={"Content-Type": "application/json"},
                      data=json.dumps({"value": value}).encode() if method == "PUT" else None)
    try:
        with urlopen(request, timeout=10) as response:
            status = response.status
            body = json.load(response)
            return status, (status == expected and isinstance(body, dict)
                            and body.get("value") == value and body.get("key") == url.rsplit("/", 1)[1])
    except HTTPError as error:
        error.close()
        return error.code, False
    except (OSError, URLError, ValueError):
        return None, False


def key_for(topology, table, shard, prefix):
    return next(f"{prefix}_{i}" for i in range(1000) if topology.owner(table, f"{prefix}_{i}") == shard)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--seconds", required=True, type=int)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--topology", type=Path, default=ROOT / "config/m3-topology.example.json")
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    topology = ReplicaTopology.from_file(args.topology)
    origin = args.url.rstrip("/")
    table = f"slo_{uuid4().hex}"
    body = json.dumps({"table_name": table, "partition_key": "id"}).encode()
    with urlopen(Request(f"{origin}/tables", data=body, method="POST",
                         headers={"Content-Type": "application/json"}), timeout=10) as response:
        if response.status != 201:
            raise RuntimeError("Could not register probe table")
    records = f"{origin}/tables/{table}/records"
    keys = {shard: key_for(topology, table, shard, "known") for shard in topology.shards}
    for key in keys.values():
        if not matches_contract(f"{records}/{key}", "PUT", 201, "probe")[1]:
            raise RuntimeError("Could not create known probe record")

    counts = {operation: {"attempts": 0, "correct": 0} for operation in ("READ", "CREATE")}
    with args.output.open("x") as output:
        deadline = time.monotonic() + args.seconds
        try:
            while time.monotonic() < deadline:
                for shard, key in keys.items():
                    writes = key_for(topology, table, shard, f"write_{uuid4().hex}")
                    for op, route, method, expected in (("READ", key, "GET", 200), ("CREATE", writes, "PUT", 201)):
                        started = datetime.now(timezone.utc).isoformat()
                        status, correct = matches_contract(f"{records}/{route}", method, expected, "probe")
                        counts[op]["attempts"] += 1
                        counts[op]["correct"] += correct
                        output.write(json.dumps(dict(started=started, operation=op, shard_id=shard,
                                                     status=status, correct=correct)) + "\n")
                        output.flush()
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    for values in counts.values():
        attempts = values["attempts"]
        values["passed"] = values["correct"] / attempts >= .99 if attempts else None
    print(json.dumps(counts, indent=2))


if __name__ == "__main__":
    main()
