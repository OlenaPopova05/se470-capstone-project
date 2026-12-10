"""Run the M5 scaling controller against local replica processes."""

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

from kvstore.scaling import INTERVAL, MonitoringError, Prometheus, ScalingPolicy
from kvstore.topology import ReplicaTopology


LOG = logging.getLogger(__name__)


class LocalReplicas:
    def __init__(self, topology, state_dir, coordinator, broker, revision):
        self.topology = topology
        self.directory = state_dir
        self.directory.mkdir(parents=True, exist_ok=True)
        self.coordinator = coordinator
        self.broker = broker
        self.revision = revision
        self.processes = {}

    def start(self, shard):
        for spec in self.topology.shards[shard]:
            process = self.processes.get(spec.replica_id)
            if process is not None and process.poll() is None:
                continue
            env = {**os.environ, "SHARD_ID": shard, "REPLICA_ID": spec.replica_id, "REPLICA_ROLE": spec.role,
                   "REPLICA_DB_PATH": str(self.directory / f"{spec.replica_id}.sqlite"),
                   "COORDINATOR_URL": self.coordinator, "KAFKA_BOOTSTRAP_SERVERS": self.broker,
                   "REGISTRATION_INTERVAL": "2", "HOST": "127.0.0.1", "PORT": str(spec.port),
                   "REPLICA_ADDRESS": f"http://127.0.0.1:{spec.port}", "METRICS_HOST": "0.0.0.0",
                   "METRICS_PORT": str(spec.port + 1100), "ARTIFACT_REVISION": self.revision}
            with (self.directory / f"{spec.replica_id}.log").open("ab") as log:
                self.processes[spec.replica_id] = subprocess.Popen(
                    [sys.executable, "-m", "kvstore.replica"], env=env, stdout=log,
                    stderr=subprocess.STDOUT, start_new_session=True)

    def stop(self, shard):
        for spec in self.topology.shards[shard]:
            process = self.processes.pop(spec.replica_id, None)
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


class CoordinatorControl:
    def __init__(self, origin, token):
        self.url = origin.rstrip("/") + "/internal/rebalance"
        self.token = token

    def call(self, shards=None):
        data = json.dumps(shards).encode() if shards is not None else None
        request = Request(self.url, data=data, headers={
            "X-Repair-Token": self.token, "Content-Type": "application/json",
        })
        with urlopen(request, timeout=5) as response:
            return json.load(response)


class LocalController:
    def __init__(self, topology, processes, control, prometheus, policy):
        self.baseline = list(topology.active_shards)
        extra = set(topology.shards) - set(self.baseline)
        if len(self.baseline) != 2 or len(extra) != 1:
            raise ValueError("Configure two baseline shards and one extra replica set")
        self.extra = extra.pop()
        self.processes = processes
        self.control = control
        self.prometheus = prometheus
        self.policy = policy

    def tick(self, timestamp):
        status = self.control.call()
        active = status["active"]
        change = status["change"]
        if change or self.extra in active:
            self.processes.start(self.extra)
        else:
            self.processes.stop(self.extra)
        if change:
            self.policy.reset()
            return
        report = self.policy.observe(self.prometheus.history(timestamp)[0])
        if (report.evidence.get("active_shards") != sorted(active)
                or report.evidence.get("generation") != status["generation"]):
            self.policy.reset()
            return
        if report.action == "scale_up":
            self.processes.start(self.extra)
            self.control.call(sorted([*self.baseline, self.extra]))
        elif report.action == "scale_down":
            self.control.call(self.baseline)
        else:
            return
        LOG.info("%s: %s", report.action, report.evidence)
        self.policy.reset()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topology", type=Path, default=Path("config/m5-topology.local.example.json"))
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--coordinator", default="http://127.0.0.1:8080")
    parser.add_argument("--broker", default="127.0.0.1:9092")
    parser.add_argument("--prometheus", default="http://127.0.0.1:9090")
    parser.add_argument("--low-requests-per-minute", type=float, required=True)
    args = parser.parse_args()
    token = os.getenv("REPAIR_SHARED_TOKEN")
    if not token:
        parser.error("Set REPAIR_SHARED_TOKEN to the Coordinator's local control token")
    topology = ReplicaTopology.from_file(args.topology)
    processes = LocalReplicas(topology, args.state_dir, args.coordinator, args.broker,
                              os.getenv("ARTIFACT_REVISION", "local"))
    control = CoordinatorControl(args.coordinator, token)
    controller = LocalController(topology, processes, control, Prometheus(args.prometheus),
                                 ScalingPolicy(args.low_requests_per_minute))
    logging.basicConfig(level=logging.INFO)
    for shard in controller.baseline:
        processes.start(shard)
    try:
        while True:
            now = time.time()
            # Leave room for the five-second recording rule evaluation to become queryable.
            timestamp = int(now - 2) // INTERVAL * INTERVAL
            try:
                controller.tick(timestamp)
            except (MonitoringError, OSError, ValueError) as error:
                controller.policy.reset()
                LOG.warning("Scaling observation skipped: %s", error)
            time.sleep(max(.05, timestamp + INTERVAL + 2 - time.time()))
    except KeyboardInterrupt:
        pass
    finally:
        for shard in topology.shards:
            processes.stop(shard)


if __name__ == "__main__":
    main()
