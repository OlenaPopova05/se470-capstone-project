# Milestone 2 AWS YCSB comparison baseline

Run started 2026-11-20 00:15:27 UTC against the public Coordinator in `us-east-1` with two private shards. YCSB 0.17.0 ran on a macOS arm64 client with Java 21 and four threads. The binding explicitly uses HTTP/1.1. The workload loads 1,000 records with ten 100-byte fields each, then performs 5,000 reads with a Zipfian key distribution. Both phases completed with exactly the expected number of `Return=OK` operations.

| Phase | Successful operations | Throughput (ops/s) | Average latency (ms) | p95 (ms) | p99 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| INSERT | 1,000 | 19.05 | 209.07 | 342.53 | 452.86 |
| READ | 5,000 | 28.19 | 141.20 | 192.90 | 227.84 |

Values are rounded from `load.txt` and `read.txt`. YCSB reports latency in microseconds; this table converts it to milliseconds. The phases ran separately, so each throughput is a phase result. This single run includes the client-to-Coordinator network and Coordinator-to-shard path. It is not an isolated server benchmark or a measure of statistical variability; later milestones should use the same workload and similar client location. The deployed EC2 instance type was not independently checked; the application template and workflow default to `t3.micro`. See `environment.txt` and `workload-m2.properties` for reproduction details.
