"""Offline delivery checks for cloud targets and the scoped EC2 executor."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from kvstore.aws_scaling import EC2Capacity, baseline_prepare
from kvstore.scaling import Measurements, MonitoringError
from kvstore.topology import ReplicaTopology


ROOT = Path(__file__).resolve().parents[1]
ID = "i-0123456789abcdef0"


def instance(state, name="capstone-m5-replica-d"):
    return json.dumps({"Reservations": [{"Instances": [
        {"InstanceId": ID, "State": {"Name": state}, "Tags": [{"Key": "Name", "Value": name}]},
    ]}]})


class M5DeliveryTest(unittest.TestCase):
    def test_host_actions_are_tag_checked_and_idempotent(self):
        executor = EC2Capacity(ID, "test-academy", "us-east-1")
        with patch("kvstore.aws_scaling.subprocess.check_output", side_effect=[
            instance("stopped"), "{}", instance("pending"), instance("running"), "{}", instance("stopping"),
        ]) as cli:
            executor.start("shard-3")
            executor.start("shard-3")
            executor.stop("shard-3")
            executor.stop("shard-3")
        calls = [call.args[0] for call in cli.call_args_list]
        self.assertTrue(all(command[-2:] == ["--instance-ids", ID] for command in calls))
        self.assertEqual([command[-3] for command in calls], [
            "describe-instances", "start-instances", "describe-instances",
            "describe-instances", "stop-instances", "describe-instances",
        ])
        with self.assertRaisesRegex(ValueError, "only manages shard-3"):
            executor.stop("shard-1")
        with patch("kvstore.aws_scaling.subprocess.check_output", return_value=instance("running", "broker")):
            with self.assertRaisesRegex(ValueError, "tagged M5 host D"):
                executor.stop("shard-3")

    def test_baseline_requires_ready_staged_capacity_and_no_handoff(self):
        status = {"active": ["shard-1", "shard-2"], "change": None}
        control = SimpleNamespace(call=lambda: status)
        samples = [({"signal": "ready", "shard_id": f"shard-{n}"}, 3) for n in range(1, 4)]
        monitoring = SimpleNamespace(history=lambda end: [Measurements(end, samples)])
        operations = []
        capacity = SimpleNamespace(state=lambda: "running", stop=operations.append)
        baseline_prepare(control, monitoring, capacity, 0)
        self.assertEqual(operations, ["shard-3"])
        samples.pop()
        with self.assertRaisesRegex(MonitoringError, "shard-3"):
            baseline_prepare(control, monitoring, capacity, 0)
        status["change"] = {"phase": "cleanup"}
        with self.assertRaisesRegex(ValueError, "settled"):
            baseline_prepare(control, monitoring, capacity, 0)
        self.assertEqual(operations, ["shard-3"])

    def test_monitoring_targets_cover_configured_replica_roles(self):
        topology = ReplicaTopology.from_file(ROOT / "config/m5-topology.aws.example.json")
        self.assertEqual(topology.active_shards, ("shard-1", "shard-2"))
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run([sys.executable, ROOT / "infra/monitoring/write-targets.py", directory,
                            "--aws-hosts", "10.0.1.10", "10.0.2.11", "10.0.3.12", "10.0.2.13", "10.0.2.14",
                            "--aws-extra-host", "10.0.2.15"], check=True)
            results = json.loads((Path(directory) / "kvstore.json").read_text())
        targets = {entry["labels"]["replica_id"]: entry for entry in results
                   if entry["labels"]["component"] == "replica"}
        self.assertEqual(targets.keys(), topology.by_id.keys())
        for identity, spec in topology.by_id.items():
            self.assertEqual(targets[identity]["labels"]["role"], spec.role)
            self.assertEqual(targets[identity]["labels"]["shard_id"], spec.shard_id)
            self.assertTrue(targets[identity]["targets"][0].endswith(f":{spec.port + 1100}"))
        self.assertEqual(targets["shard-3-leader"]["targets"], ["10.0.2.15:9183"])
        self.assertEqual(targets["shard-3-follower-1"]["targets"], ["10.0.2.11:9183"])
        self.assertEqual(targets["shard-3-follower-2"]["targets"], ["10.0.3.12:9183"])
