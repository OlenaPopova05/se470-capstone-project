# Milestone 3 AWS Academy deployment

The M3 [CloudFormation template](application-m3.yaml) and [manual GitHub Actions workflow](../../.github/workflows/deploy-m3.yaml) target the existing capstone-application stack. M2's template and workflow remain separate. The workflow deploys the M1 network and artifact stacks first in us-east-1.

## Placement and network paths

| EC2 host | Subnet | Default type | Root gp2 | Native services |
| --- | --- | --- | ---: | --- |
| Coordinator | Public | t3.micro | 8 GiB | Coordinator and table catalog |
| Replica A | Private 1 | t3.small | 8 GiB | shard-1 leader, shard-2 follower-1 |
| Replica B | Private 2 | t3.small | 8 GiB | shard-1 follower-1, shard-2 leader |
| Replica C | Private 1 | t3.small | 8 GiB | shard-1 follower-2, shard-2 follower-2 |
| Kafka | Private 1 | t3.small | 16 GiB | Kafka 4.3.2 KRaft broker and topic initializer |

The Coordinator exposes TCP 8080 to the configured client and CI runner CIDRs. Replica hosts call its private TCP 8080 for registration. Only the Coordinator security group can call replica TCP 8081 and 8082. Only the replica security group can call the Kafka broker's private TCP 9092. The KRaft controller listener binds to loopback TCP 9093. The private hosts have no public addresses or NAT; the existing S3 gateway endpoint delivers their artifacts. The static topology is bundled at /opt/kvstore/config/m3-topology.example.json.

## Before running the workflow

1. Start the AWS Academy lab. Set GitHub Actions secrets AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, and AWS_SESSION_TOKEN to its current temporary credentials.
2. Generate a random repair token with **openssl rand -hex 32** and save the 64-character result as the GitHub Actions secret M3_REPAIR_TOKEN. The workflow uploads it as an SSE-S3 object and passes only its S3 key through CloudFormation. The existing instance profile can read that object. Restrict bucket and profile access; the token object is versioned with the bucket.
3. Find an Academy-approved Amazon Linux 2023 x86_64 AMI ID, its root device name, and your public client IPv4 /32. The Python wheel bundle targets CPython 3.11 and AL2023's glibc 2.34. The default t3.small broker size is an unverified initial choice.
4. Run **Deploy replicated store to AWS Academy** manually. Keep `read_quorum` at 3 for the strict baseline and leave the M4 and M5 inputs off for an M3 deployment. The workflow builds the Python archive, downloads Kafka 4.3.2 from Apache, checks its published SHA-512, uploads both to S3, deploys five instances, waits for Coordinator health and readiness, and tests a write and quorum read on each logical shard.

The broker installs [Amazon Corretto 17](https://docs.aws.amazon.com/corretto/latest/corretto-17-ug/amazon-linux-install.html), uses [standalone KRaft formatting](https://kafka.apache.org/43/operations/kraft/) only when its data directory is empty, and creates the two shard topics with one partition, replication factor 1, and unlimited time/size retention. Kafka 4.3.2's [binary and checksum](https://kafka.apache.org/community/downloads/) are pinned in the workflow and checked again on the broker. The broker uses a 512 MiB JVM heap as a starting point for the 2 GiB host, not a proven capacity guarantee.

## Data and updates

The Coordinator catalog lives at /var/lib/kvstore/coordinator/catalog.sqlite; each replica has its own database under /var/lib/kvstore/replicas; Kafka stores logs and KRaft metadata under /var/lib/kafka/data. Artifact refresh extracts code into /opt/kvstore and Kafka binaries into /opt/kafka. Systemd runs Python services as the kvstore user and Kafka as the kafka user. On reboot or stop/start, the refresh service downloads current S3 artifacts and restarts native services without resetting these data directories. [CloudFormation restarts EBS-backed EC2 when user data changes](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-ec2-instance.html); ArtifactRevision triggers that path on workflow updates.

Root EBS has DeleteOnTermination enabled. Replacing an instance or deleting the stack removes that instance's data and may require follower replay or manual catalog restoration. Complete broker log loss is outside automatic recovery. Do not change the AMI, root mapping, subnet, or network interface properties after loading test data without checking whether CloudFormation will replace the instance. M2 in-memory records are not migrated.

## First deployed verification

The workflow's successful GET checks exercise the configured read quorum. With R=3, both shard checks require all six replica processes to be registered and ready. Its PUT checks also require both leaders and Kafka publication. Before benchmarking, inspect each host's cloud-init output, systemd service status, memory, and free disk. On the broker, inspect /var/lib/kafka/data and the topic initializer service. The [feasibility review](../../openspec/implement-replicated-store/feasibility.md) flags broker memory and disk as unverified; increase its size or revise placement if it cannot run reliably.

Service names are kvstore-m3-refresh.service, kvstore-m3-coordinator.service, kvstore-m3-replica@shard-1.service, kvstore-m3-replica@shard-2.service, kvstore-m3-kafka.service, and kvstore-m3-topics.service. After testing, delete the application stack as planned. The versioned S3 bucket must be emptied of **all object versions** before its stack can be deleted.

The M3 stack was deployed in AWS Academy. The [follower outage and recovery record](../../docs/evidence/m3-follower-recovery-20261204.md) reports `UPDATE_COMPLETE`, successful writes and `R=3` reads on both logical shards, an explicit `503` while a follower host was stopped, and successful reads after it restarted. The [M3 YCSB result](../../benchmark/ycsb/results/20261203T225652Z-96178/summary.md) records 1,000 successful inserts and 5,000 successful reads. These are recorded runs, not a live status check of the current lab session.
