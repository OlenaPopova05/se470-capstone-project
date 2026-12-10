"""Run the existing scaling policy with a scoped EC2 host D executor."""

import argparse
import json
import logging
import os
import re
import subprocess
import time

from kvstore.local_scaling import CoordinatorControl, LocalController
from kvstore.scaling import INTERVAL, MonitoringError, Prometheus, ScalingPolicy
from kvstore.topology import ReplicaTopology


class EC2Capacity:
    def __init__(self, instance_id, profile, region):
        if not re.fullmatch(r"i-[a-f0-9]{8,17}", instance_id):
            raise ValueError("Supply the ReplicaHostDId stack output")
        self.instance_id = instance_id
        self.command = ["aws", "--profile", profile, "--region", region, "--output", "json", "ec2"]

    def _call(self, action):
        command = [*self.command, action, "--instance-ids", self.instance_id]
        return json.loads(subprocess.check_output(command, text=True, timeout=10))

    def state(self):
        instances = [instance for reservation in self._call("describe-instances")["Reservations"]
                     for instance in reservation["Instances"]]
        if (len(instances) != 1 or instances[0]["InstanceId"] != self.instance_id
                or not any(tag == {"Key": "Name", "Value": "capstone-m5-replica-d"}
                           for tag in instances[0].get("Tags", []))):
            raise ValueError("EC2 executor only manages the tagged M5 host D")
        return instances[0]["State"]["Name"]

    def start(self, shard):
        if shard != "shard-3":
            raise ValueError("EC2 executor only manages shard-3")
        state = self.state()
        if state == "stopped":
            self._call("start-instances")
        elif state not in ("running", "pending"):
            raise ValueError(f"Host D cannot start from {state}")

    def stop(self, shard):
        if shard != "shard-3":
            raise ValueError("EC2 executor only manages shard-3")
        state = self.state()
        if state == "running":
            self._call("stop-instances")
        elif state not in ("stopped", "stopping"):
            raise ValueError(f"Host D cannot stop from {state}")


def baseline_prepare(control, monitoring, capacity, end):
    status = control.call()
    if sorted(status["active"]) != ["shard-1", "shard-2"] or status["change"]:
        raise ValueError("Baseline preparation requires a settled two-shard ring")
    if capacity.state() in ("stopped", "stopping"):
        return
    metrics = monitoring.history(end)[0]
    for shard in ("shard-1", "shard-2", "shard-3"):
        if metrics.value("ready", shard_id=shard) != 3:
            raise ValueError(f"Wait for three ready replicas on {shard} before stopping D")
    capacity.stop("shard-3")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance-id", required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--coordinator", default="http://127.0.0.1:18080")
    parser.add_argument("--prometheus", default="http://127.0.0.1:19090")
    parser.add_argument("--topology", default="config/m5-topology.aws.example.json")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare-baseline", action="store_true")
    mode.add_argument("--low-requests-per-minute", type=float)
    args = parser.parse_args()
    token = os.getenv("REPAIR_SHARED_TOKEN")
    if not token:
        parser.error("Set the Coordinator control token in REPAIR_SHARED_TOKEN")
    capacity = EC2Capacity(args.instance_id, args.profile, args.region)
    monitoring = Prometheus(args.prometheus)
    control = CoordinatorControl(args.coordinator, token)
    if args.prepare_baseline:
        baseline_prepare(control, monitoring, capacity, int(time.time() - 2) // INTERVAL * INTERVAL)
        return

    policy = ScalingPolicy(args.low_requests_per_minute)
    controller = LocalController(ReplicaTopology.from_file(args.topology), capacity, control, monitoring, policy)
    logging.basicConfig(level=logging.INFO)
    try:
        while True:
            timestamp = int(time.time() - 2) // INTERVAL * INTERVAL
            try:
                controller.tick(timestamp)
            except (MonitoringError, OSError, ValueError, subprocess.SubprocessError) as error:
                policy.reset()
                logging.warning("Scaling observation skipped: %s", error)
            time.sleep(max(.05, timestamp + INTERVAL + 2 - time.time()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
