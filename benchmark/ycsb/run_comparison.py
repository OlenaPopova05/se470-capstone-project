#!/usr/bin/env python3
"""Run one comparable YCSB scenario against an M2, M3 or M4 Coordinator."""

import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from server_measurements import CLIENT_TARGET_MS, snapshot, write_server_evidence


ROOT = Path(__file__).resolve().parents[2]
BENCHMARK = ROOT / "benchmark" / "ycsb"
SCENARIOS = {
    "insert-only": (0.0, 1.0),
    "read-only": (1.0, 0.0),
    "read-heavy": (0.95, 0.05),
    "balanced": (0.5, 0.5),
}
THREADS = 4


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command_output(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def request_json(url, method="GET", payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    request = Request(url, data=data, headers=headers, method=method)
    with urlopen(request, timeout=10) as response:
        body = response.read()
        return response.status, json.loads(body) if body else None


def workload_text(record_count, operation_count, read_share, insert_share):
    return "\n".join([
        "workload=site.ycsb.workloads.CoreWorkload",
        f"recordcount={record_count}",
        f"operationcount={operation_count}",
        "fieldcount=10",
        "fieldlength=100",
        "readallfields=true",
        "insertorder=hashed",
        "requestdistribution=zipfian",
        f"readproportion={read_share}",
        f"insertproportion={insert_share}",
        "updateproportion=0",
        "scanproportion=0",
        "readmodifywriteproportion=0",
        "measurementtype=hdrhistogram",
        "hdrhistogram.percentiles=50,95,99",
        "",
    ])


def parse_ycsb(path):
    metrics = {}
    for line in path.read_text().splitlines():
        match = re.match(r"^\[([^]]+)\], ([^,]+), (.+)$", line)
        if match:
            metrics.setdefault(match.group(1), {})[match.group(2)] = match.group(3)
    return metrics


def run_ycsb(classpath, mode, workload, url, table, path, overrides=(), *, threads=THREADS):
    args = ["java", "-cp", classpath, "site.ycsb.Client", mode,
            "-db", "edu.capstone.ycsb.KvstoreDB", "-P", str(workload),
            "-p", f"kvstore.url={url}", "-p", f"table={table}",
            "-threads", str(threads), *overrides]
    print(f"{utc_now()}  {path.name}: starting", flush=True)
    with path.open("w") as output:
        result = subprocess.run(args, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f"YCSB exited {result.returncode}; see {path}")
    metrics = parse_ycsb(path)
    if "OVERALL" not in metrics:
        raise RuntimeError(f"YCSB produced no overall metrics; see {path}")
    print(f"{utc_now()}  {path.name}: {metrics['OVERALL'].get('Throughput(ops/sec)')} ops/s", flush=True)
    return metrics


def require_success(metrics, expected):
    operations = sum(int(metrics.get(op, {}).get("Operations", 0)) for op in ("READ", "INSERT"))
    successes = sum(int(metrics.get(op, {}).get("Return=OK", 0)) for op in ("READ", "INSERT"))
    if operations != expected or successes != expected:
        raise RuntimeError(f"Expected {expected} successful operations; got {successes}/{operations}")
    return operations, successes


def summarize(metrics, expected, *, allow_failures=False):
    if allow_failures:
        attempts_by_op = {
            op: sum(int(count) for status, count in metrics.get(op, {}).items() if status.startswith("Return="))
            for op in ("READ", "INSERT")
        }
        operations = sum(attempts_by_op.values())
        successes = sum(int(metrics.get(op, {}).get("Return=OK", 0)) for op in attempts_by_op)
        if operations != expected:
            raise RuntimeError(f"Expected {expected} attempts; got {operations}")
    else:
        operations, successes = require_success(metrics, expected)
    result = {
        "operations": operations,
        "successful": successes,
        "error_rate": (operations - successes) / operations,
        "throughput_ops_s": float(metrics["OVERALL"]["Throughput(ops/sec)"]),
        "latency_ms": {},
    }
    if allow_failures:
        result["client_availability"] = {}
        for operation, group in (("READ", "reads"), ("INSERT", "writes")):
            good = int(metrics.get(operation, {}).get("Return=OK", 0))
            attempts = attempts_by_op[operation]
            result["client_availability"][group] = {
                "correct": good, "attempts": attempts, "passed": good / attempts >= .99 if attempts else None,
            }
    for operation in ("READ", "INSERT"):
        data = metrics.get(operation)
        if not data or int(data.get("Operations", 0)) == 0:
            continue
        result["latency_ms"][operation] = {
            "count": int(data["Operations"]),
            "average": float(data["AverageLatency(us)"]) / 1000,
            "p50": float(data["50thPercentileLatency(us)"]) / 1000,
            "p95": float(data["95thPercentileLatency(us)"]) / 1000,
            "p99": float(data["99thPercentileLatency(us)"]) / 1000,
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--milestone", type=int, choices=(2, 3, 4), required=True)
    parser.add_argument("--prometheus-url", help="Prometheus origin or SSH tunnel for M4 server measurements")
    parser.add_argument("--url", required=True, help="Coordinator origin, without a path")
    parser.add_argument("--scenario", choices=SCENARIOS, required=True)
    parser.add_argument("--repeat", type=int, required=True)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--record-count", type=int, default=10_000)
    parser.add_argument("--operation-count", type=int, default=10_000)
    parser.add_argument("--warmup-count", type=int, default=1_000)
    parser.add_argument("--output-root", type=Path, default=BENCHMARK / "results-comparison")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.experiment_id):
        parser.error("experiment-id must contain only letters, digits, underscores, or hyphens")
    if any(value <= 0 for value in (args.repeat, args.record_count,
                                     args.operation_count, args.warmup_count)):
        parser.error("repeat and operation counts must be positive")
    if not re.fullmatch(r"https?://[^/]+/?", args.url):
        parser.error("url must be a Coordinator origin such as http://host:8080")
    if args.milestone == 4 and not args.prometheus_url:
        parser.error("M4 requires --prometheus-url")
    url = args.url.rstrip("/")
    read_share, insert_share = SCENARIOS[args.scenario]

    status, health = request_json(f"{url}/health")
    if status != 200 or health != {"status": "healthy"}:
        raise RuntimeError(f"Coordinator health check failed: {status} {health}")

    maven_args = ["mvn", "-q", "-f", str(BENCHMARK / "pom.xml")]
    if os.environ.get("MAVEN_REPO_LOCAL"):
        maven_args.append(f"-Dmaven.repo.local={os.environ['MAVEN_REPO_LOCAL']}")
    maven_args += ["package", "org.apache.maven.plugins:maven-dependency-plugin:3.9.0:build-classpath",
                   f"-Dmdep.outputFile={BENCHMARK / 'target' / 'classpath.txt'}"]
    subprocess.run(maven_args, cwd=ROOT, check=True)
    classpath = f"{BENCHMARK / 'target' / 'classes'}:{(BENCHMARK / 'target' / 'classpath.txt').read_text().strip()}"

    directory = args.output_root / args.experiment_id / f"m{args.milestone}" / args.scenario / f"run-{args.repeat}"
    if directory.exists():
        raise RuntimeError(f"Result directory already exists: {directory}")
    directory.mkdir(parents=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    table_suffix = f"m{args.milestone}_{stamp}_{os.getpid()}"
    warm_table = f"ycsb_w_{table_suffix}"
    measured_table = f"ycsb_{table_suffix}"
    workload = directory / "workload.properties"
    workload.write_text(workload_text(args.record_count, args.operation_count,
                                     read_share, insert_share))
    binding = BENCHMARK / "src/main/java/edu/capstone/ycsb/KvstoreDB.java"
    metadata = {
        "started_utc": utc_now(),
        "milestone": args.milestone,
        "scenario": args.scenario,
        "repeat": args.repeat,
        "experiment_id": args.experiment_id,
        "coordinator_url": url,
        "threads": THREADS,
        "record_count": args.record_count,
        "operation_count": args.operation_count,
        "warmup_count": args.warmup_count,
        "read_share": read_share,
        "insert_share": insert_share,
        "warmup_table": warm_table,
        "measured_table": measured_table,
        "measured_initial_records": 0 if args.scenario == "insert-only" else args.record_count,
        "warmup_on_separate_table": True,
        "global_database_reset_between_runs": False,
        "client_os": platform.platform(),
        "git_revision": command_output("git", "rev-parse", "HEAD"),
        "git_worktree_status": command_output("git", "status", "--short"),
        "runner_sha256": sha256(Path(__file__)),
        "binding_sha256": sha256(binding),
        "workload_sha256": sha256(workload),
    }
    metadata["java_version"] = subprocess.run(["java", "-version"], cwd=ROOT,
        capture_output=True, text=True, check=True).stderr.splitlines()[0]
    (directory / "environment.json").write_text(json.dumps(metadata, indent=2) + "\n")

    try:
        for table in (warm_table, measured_table):
            code, body = request_json(f"{url}/tables", "POST",
                                      {"table_name": table, "partition_key": "id"})
            if code != 201:
                raise RuntimeError(f"Table registration failed: {code} {body}")
        warm_load = run_ycsb(classpath, "-load", workload, url, warm_table,
            directory / "warmup-load.txt", ("-p", f"recordcount={args.warmup_count}"))
        require_success(warm_load, args.warmup_count)
        warm_read = run_ycsb(classpath, "-t", workload, url, warm_table,
            directory / "warmup-read.txt", ("-p", f"recordcount={args.warmup_count}",
            "-p", f"operationcount={args.warmup_count}", "-p", "readproportion=1.0",
            "-p", "insertproportion=0.0"))
        require_success(warm_read, args.warmup_count)

        insert_only = args.scenario == "insert-only"
        if not insert_only:
            preload = run_ycsb(classpath, "-load", workload, url, measured_table,
                               directory / "preload.txt")
            require_success(preload, args.record_count)
        before = None
        if args.prometheus_url:
            time.sleep(6)
            before = snapshot(args.prometheus_url)
        started = time.time()
        measured = run_ycsb(classpath, "-load" if insert_only else "-t", workload, url,
                            measured_table, directory / "measure.txt")
        finished = time.time()
        expected = args.record_count if insert_only else args.operation_count
        if args.prometheus_url:
            time.sleep(6)
            after = snapshot(args.prometheus_url)
            write_server_evidence(directory / "server-measurements.json", args.prometheus_url,
                                  before, started, finished, after)
        summary = summarize(measured, expected, allow_failures=args.milestone == 4)
        if args.milestone == 4:
            summary["client_latency_slo"] = {
                op: {"target_ms": target,
                     "passed": summary["latency_ms"][op]["p99"] <= target
                     if op in summary["latency_ms"] else None}
                for op, target in CLIENT_TARGET_MS.items()
            }
        summary["completed_utc"] = utc_now()
        (directory / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(f"Complete: {directory}", flush=True)
    except Exception as error:
        (directory / "failure.txt").write_text(f"{utc_now()} {type(error).__name__}: {error}\n")
        raise


if __name__ == "__main__":
    try:
        main()
    except (HTTPError, URLError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
