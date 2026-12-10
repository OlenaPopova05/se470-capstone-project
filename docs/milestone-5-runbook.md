# Milestone 5 Delivery and Defense

## Local checks

Use `bash -n` on the application scripts and `cfn-lint` on the network, artifact and application templates. Run `.venv/bin/python -m unittest discover -s tests -p test_m5_delivery.py` to verify the three replica sets in monitoring discovery, the baseline gate and the AWS CLI arguments against a mock. The deployment workflow runs these delivery tests before configuring AWS credentials. The [benchmark guide](../benchmark/ycsb/README.md#milestone-5-benchmark) covers the local rehearsal.

## Final Academy session

1. Confirm the course accepts starting a prepared instance as scale-out. Verify inventory, quota, credits, session identity, and permission for describing, starting and stopping D with the intended Academy CLI profile. Use EC2 start and stop dry runs once the instance exists. The EC2 executor uses the operator's profile. The EC2 instance profile continues to deliver artifacts from S3.
2. Dispatch [the replicated deployment workflow](../.github/workflows/deploy-m3.yaml) with `enable_m5`, `enable_m4_monitoring` and `read_quorum=3`. Supply the allowed operator CIDR and monitoring SSH key pair. The workflow checks builds and quorum CRUD on the two serving shards. The template creates D in a private subnet for initial bootstrap. Host D serves as shard-3 leader with followers on A and B. Coordinator and Prometheus access only the relevant private application and metrics ports through security group references.
3. Read `ReplicaHostDId`, `CoordinatorInternalUrl` and `MonitoringPublicIp` from stack outputs. Open SSH forwards from workstation loopback port 18080 to the private Coordinator address on port 8080, from 19090 to the monitoring host's loopback port 9090, and from 13000 to its loopback port 3000. For example, use the actual values for `coordinator_private_ip` and `monitoring_public_ip` with the existing private key:

   ```bash
   ssh -N -i "$monitoring_key" \
     -L "127.0.0.1:18080:$coordinator_private_ip:8080" \
     -L 127.0.0.1:19090:127.0.0.1:9090 -L 127.0.0.1:13000:127.0.0.1:3000 \
     "ec2-user@$monitoring_public_ip"
   ```

4. Confirm build revision on `/version` and in `kvstore_build_info` on all expected Coordinator and replica targets. Wait for three ready replicas per configured shard. Supply the repair token in `REPAIR_SHARED_TOKEN` for the private executor and run the baseline preparation command. It checks the committed two-shard ring and staged readiness before stopping D.

   ```bash
   .venv/bin/python -m kvstore.aws_scaling --instance-id "$host_d" \
     --profile "$academy_profile" --prepare-baseline
   ```

5. Wait for D to be stopped and six EC2 instances to be running. With the controller off, use the public Coordinator URL and Prometheus tunnel for the M2 baseline and fixed profile. Record the healthy two-shard demand for the chosen load mix before selecting the low request rate budget.
6. Keep the SSH forwards open and run the executor with `--low-requests-per-minute "$low_requests_per_minute"` in place of `--prepare-baseline`. Save its output with the benchmark evidence. Its policy decisions include the observation's Unix timestamp and generation. Run the matching autoscaling workload. If sustained demand never qualifies, inspect achieved throughput, actual p99 and the health gates. Record the observation and repeat both fixed and autoscaling profiles if you change offered load.
7. Follow the demo and benchmark timeline through drain, reverse handoff and D stopped. Export evidence, verify that it opens, then tear down via the [existing stack runbook](../infra/application/README-m3.md). Use the exported evidence for the final comparison.

## Demo and walkthroughs

- Show the baseline ring and replica targets, then show the policy's 45-second p99 window and the three-replica readiness boundary. Follow the timeline to the first observed request on shard-3. During cooldown show the ten-minute window, the reverse handoff, and D stopped.
- Trace a key that changes owner. Walk through the source snapshot and matching Kafka offset, journaled import, fenced writes and the generation commit. Point out the tombstone preserved at the destination and the retired source copy. [Coordinator handoff](../kvstore/rebalance.py)
- Compare the ops-agent output for an overloaded healthy shard and a quorum or lag incident. Explain how the agent matches Alertmanager labels to measurements and how a proposed action is verified. The operator's executor makes the capacity calls through the same deterministic policy. [Ops agent](../kvstore/ops_agent.py) · [EC2 executor](../kvstore/aws_scaling.py)
- Present client latency and throughput beside the server p99, operational errors, shard sizes, traffic shares and active node counts. Compare the fixed and autoscaling runs at equal offered load. Report gains and losses against the M2 baseline with the changed deployment conditions.
