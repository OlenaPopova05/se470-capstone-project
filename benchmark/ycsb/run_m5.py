#!/usr/bin/env python3
"""Run the M2 baseline or a repeatable M5 load profile and capture its timeline."""

import argparse
import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Thread

from run_comparison import (BENCHMARK, ROOT, command_output, request_json, require_success,
                            run_ycsb, sha256, workload_text)
from server_measurements import CLIENT_TARGET_MS, query


SIGNALS = {
    "active": "kvstore_shard_active",
    "generation": "kvstore_ring_generation",
    "migration": "kvstore_migration_phase",
    "ready": "kvstore_ready_replicas",
    "processes": 'sum(up{job="kvstore"}) + sum(probe_success{job="kafka"})',
    "keys": "kvstore_active_keys",
    "tombstones": "kvstore_tombstones",
    "p99_seconds": "kvstore:coordinator_p99_seconds",
    "requests": 'sum by (shard_id,operation,outcome) (kvstore_requests_total{component="coordinator"})',
    "ops_s": 'sum by (shard_id,operation,outcome) (rate(kvstore_requests_total{component="coordinator"}[1m]))',
}
EXPRESSION = " or ".join(f'label_replace(({expr}), "signal", "{name}", "", ".*")'
                         for name, expr in SIGNALS.items())


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def jsonl(file, payload):
    file.write(json.dumps({"utc": utc(), **payload}, allow_nan=False) + "\n")
    file.flush()


def series(rows, name):
    return [row for row in rows if row["metric"]["signal"] == name]


def ec2_inventory(args):
    if not args.ec2_ids:
        return None
    command = ["aws", "--profile", args.aws_profile, "--region", "us-east-1", "--output", "json",
               "ec2", "describe-instances", "--instance-ids", *args.ec2_ids]
    result = json.loads(subprocess.check_output(command, text=True, timeout=8))
    return {instance["InstanceId"]: instance["State"]["Name"] for group in result["Reservations"]
            for instance in group["Instances"]}


class Timeline:
    def __init__(self, args, directory):
        self.args = args
        self.directory = directory
        self.stop = Event()
        self.thread = Thread(target=self.collect, daemon=True)

    def collect(self):
        previous = None
        recorded = set()
        observed_traffic = set()
        idle_since = None
        with (self.directory / "monitoring.jsonl").open("w") as output:
            while not self.stop.is_set():
                start = time.monotonic()
                point = {"sample_started_utc": utc()}
                try:
                    rows = query(self.args.prometheus, EXPRESSION)
                    point["series"] = rows
                    active = sorted(row["metric"]["shard_id"] for row in series(rows, "active")
                                    if float(row["value"][1]) == 1)
                    phase = next((row["metric"]["phase"] for row in series(rows, "migration")), None)
                    generation = next((int(float(row["value"][1])) for row in series(rows, "generation")), None)
                    topology = [generation, active, phase]
                    if all(value is not None for value in topology) and topology != previous:
                        point["transition"] = topology
                        previous = topology
                        idle_since = start if phase == "idle" else None
                        point["generation"] = generation
                    traffic = {shard: sum(float(row["value"][1]) for row in series(rows, "ops_s")
                                          if row["metric"].get("shard_id") == shard) for shard in active}
                    if sum(traffic.values()):
                        point["traffic_share"] = {shard: value / sum(traffic.values())
                                                  for shard, value in traffic.items()}
                    for shard in active:
                        if shard not in observed_traffic and any(
                            row["metric"].get("shard_id") == shard and row["metric"].get("outcome") == "success"
                            and float(row["value"][1]) > 0
                            for row in series(rows, "requests")
                        ):
                            point.setdefault("first_observed_request_shards", []).append(shard)
                            observed_traffic.add(shard)
                    sizes = {name: {row["metric"]["shard_id"]: int(float(row["value"][1]))
                                    for row in series(rows, name)
                                    if row["metric"]["shard_id"] in active and float(row["value"][1]).is_integer()}
                             for name in ("keys", "tombstones")}
                    if (self.args.mode != "baseline" and phase == "idle"
                            and idle_since is not None and start - idle_since >= 5
                            and active and generation is not None and generation not in recorded
                            and all(set(counts) == set(active) for counts in sizes.values())):
                        point["settled_sizes"] = sizes
                        point["generation"] = generation
                        recorded.add(generation)
                except (OSError, ValueError, KeyError) as error:
                    point["monitoring_error"] = str(error)
                try:
                    inventory = ec2_inventory(self.args)
                    if inventory is not None:
                        point["ec2"] = inventory
                        point["running_ec2"] = sum(state == "running" for state in inventory.values())
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                    point["ec2_observation_error"] = str(error)
                jsonl(output, point)
                self.stop.wait(max(0, 5 - (time.monotonic() - start)))

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join()


def client_summary(metrics):
    result = {"overall": metrics["OVERALL"], "operations": {}}
    for operation, limit in CLIENT_TARGET_MS.items():
        groups = [data for name, data in metrics.items() if name == operation or name.startswith(f"{operation}-")]
        counts = {}
        for group in groups:
            for name, count in group.items():
                if name.startswith("Return="):
                    counts[name] = counts.get(name, 0) + int(count)
        attempts = sum(counts.values())
        if attempts:
            success = counts.get("Return=OK", 0)
            p99 = metrics.get(operation, {}).get("99thPercentileLatency(us)")
            p99 = float(p99) / 1000 if p99 is not None else None
            result["operations"][operation] = {
                "outcomes": counts, "attempts": attempts, "correct": success,
                "availability": success / attempts, "availability_passed": success / attempts >= .99,
                "p99_ms": p99, "p99_target_ms": limit, "p99_passed": p99 <= limit if p99 is not None else None,
            }
    return result


def classpath(args):
    target = BENCHMARK / "target"
    if not args.use_built_binding:
        command = ["mvn", "-q", "-f", str(BENCHMARK / "pom.xml")]
        if os.environ.get("MAVEN_REPO_LOCAL"):
            command.append(f"-Dmaven.repo.local={os.environ['MAVEN_REPO_LOCAL']}")
        subprocess.run([*command, "package", "org.apache.maven.plugins:maven-dependency-plugin:3.9.0:build-classpath",
                        f"-Dmdep.outputFile={target / 'classpath.txt'}"], cwd=ROOT, check=True)
    return f"{target / 'classes'}:{(target / 'classpath.txt').read_text().strip()}"


def load_profile(path):
    phases = json.loads(path.read_text())
    names = set()
    for phase in phases:
        name = phase["name"]
        if not name or not name.replace("-", "").isalnum() or name in names:
            raise ValueError(f"Invalid or duplicate phase name {name!r}")
        names.add(name)
        if any(type(phase[k]) is not int or phase[k] < 1 for k in ("seconds", "threads", "target_ops_s")):
            raise ValueError(f"Phase {name} requires positive seconds, threads and target rate")
    if not phases:
        raise ValueError("The load profile is empty")
    return phases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("baseline", "fixed", "autoscaling"), required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--prometheus", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", type=Path, default=BENCHMARK / "m5-load-profile.json")
    parser.add_argument("--records", type=int, default=10_000)
    parser.add_argument("--table", help="Name the workload table for a later matching run")
    parser.add_argument("--reuse-table", action="store_true", help="Run against an existing read-only fixture")
    parser.add_argument("--use-built-binding", action="store_true")
    parser.add_argument("--ec2-ids", nargs="+")
    parser.add_argument("--aws-profile")
    args = parser.parse_args()
    if args.ec2_ids and not args.aws_profile:
        parser.error("--ec2-ids requires an explicit --aws-profile")
    if args.records <= 0:
        parser.error("--records must be positive")
    baseline = args.mode == "baseline"
    if args.table and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", args.table):
        parser.error("Supply a valid Coordinator table name")
    if args.reuse_table and (baseline or not args.table):
        parser.error("--reuse-table requires --table and a paced profile")
    phases = [] if baseline else load_profile(args.profile)
    cp = classpath(args)
    active = query(args.prometheus, "kvstore_shard_active == 1")
    idle = query(args.prometheus, 'kvstore_migration_phase{phase="idle"} == 1')
    if len(active) != 2 or not idle:
        raise ValueError("Start each benchmark on a settled two-shard deployment")
    directory = args.output.resolve()
    directory.mkdir(parents=True)
    table = args.table or f"M5_{int(time.time())}_{os.getpid()}"
    url = args.url.rstrip("/")
    workload = directory / "workload.properties"
    if baseline:
        shutil.copyfile(BENCHMARK / "workload-m2.properties", workload)
    else:
        workload.write_text(workload_text(args.records, 1, 1, 0))
        shutil.copyfile(args.profile, directory / "load-profile.json")
    _, version = request_json(url + "/version")
    (directory / "environment.json").write_text(json.dumps({
        "mode": args.mode, "table": table, "started_utc": utc(), "url": url, "version": version,
        "reused_table": args.reuse_table,
        "client_revision": command_output("git", "rev-parse", "HEAD"), "client_os": os.uname().sysname,
        "java": subprocess.check_output(["java", "-version"], stderr=subprocess.STDOUT, text=True).splitlines()[0],
        "ycsb_version": "0.17.0", "workload_sha256": sha256(workload),
        "binding_sha256": sha256(BENCHMARK / "src/main/java/edu/capstone/ycsb/KvstoreDB.java"),
    }, indent=2) + "\n")
    if not args.reuse_table:
        request_json(url + "/tables", method="POST", payload={"table_name": table, "partition_key": "id"})
    with (directory / "phases.jsonl").open("w") as events:
        def run(name, mode, options=(), threads=4, **parameters):
            jsonl(events, {"phase": name, "event": "start", "threads": threads, **parameters})
            try:
                measured = run_ycsb(cp, mode, workload, url, table, directory / f"{name}.txt", options,
                                    threads=threads)
            except Exception as error:
                jsonl(events, {"phase": name, "event": "error", "detail": str(error)})
                raise
            jsonl(events, {"phase": name, "event": "end", **client_summary(measured)})
            return measured

        if baseline:
            with Timeline(args, directory):
                require_success(run("load", "-load"), 1000)
                run("read", "-t")
        else:
            if not args.reuse_table:
                require_success(run("preload", "-load"), args.records)
            # Give the leader gauges and a Prometheus scrape time to observe the fixed dataset.
            time.sleep(12)
            with Timeline(args, directory):
                for phase in phases:
                    seconds, rate = phase["seconds"], phase["target_ops_s"]
                    run(phase["name"], "-t", ("-target", str(rate),
                                             "-p", f"maxexecutiontime={seconds}",
                                             "-p", f"operationcount={rate * (seconds + 15)}"),
                        target_ops_s=rate, seconds=seconds, threads=phase["threads"])


if __name__ == "__main__":
    main()
