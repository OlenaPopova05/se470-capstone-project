# Milestone 2 YCSB baseline

This binding runs YCSB 0.17.0 against the public Coordinator API. It uses the
standard YCSB `CoreWorkload` generator, but maps YCSB `INSERT` to this project's
create-only `PUT` and `READ` to `GET`. The bundled YCSB REST binding expects
pre-existing URL traces and is not suitable for loading our store. `UPDATE` and
`SCAN` return `NOT_IMPLEMENTED`, so the workload sets their proportions to zero.

## Run against the two-shard AWS deployment

Install Java 11 or newer, Maven 3, and `curl` on the client. The client must be
allowed by the Coordinator security group's `ClientCidr`. On macOS, Maven can be
installed with `brew install maven`. Run from the repository root while the AWS
Academy lab is active:

```sh
bash benchmark/ycsb/run.sh http://CURRENT_COORDINATOR_PUBLIC_IP:8080
```

Set `INSTANCE_TYPE` to the deployed application stack parameter when running
the script, for example `INSTANCE_TYPE=t3.micro bash ...`. If omitted, the
result metadata marks the instance type as unverified.

The script checks `/health`, builds the Java adapter, creates a unique logical
table, loads 1,000 records with four YCSB threads, then performs 5,000 reads
with four threads. Records have ten 100-byte fields. Reads use a Zipfian key
distribution. Both phases must report exactly the requested number of
`Return=OK` operations; otherwise the script fails. Each HTTP operation has a
10-second deadline.

Raw YCSB outputs, a copy of the workload configuration, and environment
metadata are written to `benchmark/ycsb/results/<UTC timestamp>-<PID>/`. Commit
the successful result directory so that Milestones 3 and 5 can use the same
parameters. Report the `Throughput(ops/sec)`, `AverageLatency(us)`, and 95th and
99th percentile latency for `INSERT` and `READ` separately. The measurements
include the network path from the client machine to the public Coordinator;
rerun later milestones from the same kind of client and network location.

## Captured AWS baseline

The comparison baseline is in
[`results/20261120T001527Z-81647/`](results/20261120T001527Z-81647/).
See its [`summary.md`](results/20261120T001527Z-81647/summary.md) for the
measured throughput and latency, and `load.txt` and `read.txt` for the full
YCSB output.

The store uses in-memory data. Running the deployment workflow again restarts
the EC2 processes and clears benchmark records and table metadata. The script
creates a new table on every run, avoiding duplicate-record conflicts.
