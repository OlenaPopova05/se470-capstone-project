# M4 comparison run conditions

The `m4-aws-20261210` suite uses a fresh AWS Academy deployment in `us-east-1` with artifact revision `324a321515f8da24e3978421427a9332cf2b41a8-48560540791-2`. CloudFormation confirmed AMI `ami-03131b864b200af53`, root device `/dev/xvda` and read quorum three. The Coordinator is `t3.micro`. The three replica hosts and Kafka broker are `t3.small`, with a separate `t3.small` for monitoring. The write acknowledgment path uses W=1.

The benchmark uses the M3 workload order and a macOS arm64 client with Java 21 and four YCSB threads over the public Coordinator API. Each scenario uses 10,000 measured operations and ten 100-byte fields. The warm-up uses a separate table. Read workloads preload their own tables. The suite does not reset the deployment between scenarios. The [M3 conditions](../../../benchmark/ycsb/results-comparison/compare-20261205/m3/conditions.md) and each M4 run's `environment.json` record the comparability details.

The YCSB client measures the public request path. The Coordinator metrics measure request handling at the server. SLO pass/fail uses the client results per operation, and the latency alert calibration uses only populated Coordinator windows. A single run per scenario cannot establish how much an observed difference is due to instrumenting the application, the run environment or the public network path.

The Coordinator's five-minute CPU credit balance rose from 1.09 at 16:05 Kyiv time, before YCSB started, to 4.76 at 16:55, near the end of the suite. The M3 comparison began at 4.93 credits. The M4 samples showed no depletion during YCSB. See the [CloudWatch samples](coordinator-ycsb-cpu-credits.json).
