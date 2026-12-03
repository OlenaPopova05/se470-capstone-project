# Milestone 3 AWS Academy Feasibility Review

**Reviewed:** 2026-11-29

**Status:** Documented constraints, target layout, and user-reported account state reviewed. AWS resources will run only for tests and benchmarks, then be deleted.

## Evidence and Limits

The user-supplied **AWS Academy Cloud Architecting 3 — Sandbox Lab Overview** allows at most **9 EC2 instances**, only `t2`/`t3` `nano` through `medium`, and `gp2` EBS volumes of at most **35 GB each**. It lists EC2, CloudFormation, S3, and SSM but not Amazon MSK, so the accepted Kafka design uses a self-hosted broker. The [M1 quota review](../../quotas-review.md) records a **$20 credit ceiling** and an older standard EC2 quota of 256 vCPUs; the Academy 9-instance cap is more restrictive. On 2026-11-29 the user reported that the lab is off, all earlier resources were deleted, and its dashboard shows **Used $0.10 of $20**. This implies **$19.90 remaining** at that observation, but it has not been independently verified in a running lab.

The [M2 infrastructure notes](../../infra/application/README.md) document a successful `t3.micro` deployment, S3 artifact delivery to private subnets through a gateway endpoint, and attachment of the existing `myS3Role` instance profile. The [network template](../../infra/network/network.yaml) has one public and two private subnets, with the private subnets sharing a route table and S3 gateway endpoint. This is evidence for the existing delivery path, not proof that M3 Kafka and six replica processes fit the memory and disk budget.

## Target Physical Placement

Recreate the M1 network and artifact stacks, then deploy the [M3 application template](../../infra/application/application-m3.yaml) to the existing `capstone-application` stack rather than running a separate M3 stack beside M2. The M2 template remains available for its own workflow. The user reports that all M2 resources have been deleted, so the initial deployment can create only the desired **five instances**:

| Host | Subnet | Type | Root `gp2` | Processes |
| --- | --- | --- | ---: | --- |
| Coordinator | Public subnet, AZ 1 | `t3.micro` | 8 GB | Coordinator and SQLite table catalog |
| Replica host A | Private subnet 1, AZ 1 | `t3.small` | 8 GB | `shard-1` leader; `shard-2` follower |
| Replica host B | Private subnet 2, AZ 2 | `t3.small` | 8 GB | `shard-1` follower; `shard-2` leader |
| Replica host C | Private subnet 1, AZ 1 | `t3.small` | 8 GB | One follower of each logical shard |
| Kafka broker | Private subnet 1, AZ 1 | `t3.small` | 16 GB | One KRaft broker and its retained log |

Each logical shard has three application replicas on **three distinct EC2 hosts**, with an independent SQLite file per replica. Port `8081` can serve `shard-1` and `8082` can serve `shard-2` on each replica host. The table catalog uses `/var/lib/kvstore/coordinator/`; replica databases use separate directories under `/var/lib/kvstore/replicas/`; Kafka log files use `/var/lib/kafka/`. These paths stay outside `/opt/kvstore`, which the current artifact refresh extracts into. If the first deployment shows that a `t3.small` broker is insufficient, revise the broker size and cost estimate before the benchmark.

[Kafka's KRaft guidance](https://kafka.apache.org/43/operations/kraft/) describes a combined broker/controller as simpler for development and cites about 5 GB of memory and disk for a typical controller. This is not a stated hard minimum for our two-topic lab, but it is above the proposed broker's 2 GiB RAM. The broker size remains an **unverified lab hypothesis**. Observe startup, steady-state memory, producer/consumer progress, and free disk during the first deployed run; adjust the instance size if needed.

The five-instance target is below the stated nine-instance cap. A later CloudFormation update that replaces all five instances simultaneously could temporarily require ten and exceed it, so application refreshes should update running instances or replace them one at a time. This count is a planning bound, not a claim about a specific CloudFormation update sequence.

## Network and Artifact Path

- Keep the Coordinator's client API on public TCP `8080`, restricted to the existing client and CI runner CIDRs. Permit replica hosts to call its private TCP `8080` for periodic registration. Because the same application port also serves public clients, the registration handler must check the direct peer address against the configured private replica network, require the advertised endpoint host to match that peer and its port to match topology, and reject outside callers; security groups alone cannot distinguish HTTP paths.
- Permit the Coordinator security group to call replica-host TCP `8081` and `8082` for writes, versioned reads, readiness, and Read Repair. Do not expose these ports publicly. This network rule is the M3 authorization boundary for direct repair.
- Permit only the replica-host security group to reach the Kafka broker's private TCP `9092`. Keep the single-node KRaft controller listener on loopback; do not expose it through a security-group ingress rule.
- Reuse the existing S3 gateway endpoint and instance profile to deliver prebuilt application and Kafka artifacts into private subnets. The endpoint does not provide general Internet access. Validate Java/Kafka startup on the selected Amazon Linux AMI; package dependencies in S3 if private-subnet package installation is insufficient.
- A replica host in the second Availability Zone will communicate with the Coordinator and broker across AZs. The cost estimate below does not include this transfer.

## Storage and Recovery Boundary

All five root volumes are below the sandbox's 35 GB per-volume cap. The Coordinator and replica SQLite files survive process restart and ordinary EC2 stop/start when the same EBS-backed instance remains. The current M2 template uses `DeleteOnTermination: true`: terminating or replacing an instance deletes its root volume. Deleting the entire stack after a test also deletes the application data and Kafka log, so the next test or benchmark must initialize tables and load records again. The accepted ADRs permit follower recovery while the Kafka history still exists; they do not promise recovery after every resource is deleted.

Do not change `VolumeSize`, `VolumeType`, or other EBS mapping properties after M3 data exists without a migration plan: [CloudFormation documents instance replacement for those updates](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-properties-ec2-instance-ebs.html). Monitor broker free space because the accepted Kafka retention is unlimited; 16 GB is only an initial sandbox allocation, not a retention guarantee. [AWS documents that EBS volumes persist across stop/start](https://docs.aws.amazon.com/ebs/latest/userguide/EBSFeatures.html) and that `DeleteOnTermination` controls whether the root volume survives termination [here](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/configure-root-volume-delete-on-termination.html).

## Cost Estimate for Short Test Sessions

This is a planning estimate for Linux On-Demand in `us-east-1`, not a live AWS bill. [AWS lists](https://aws.amazon.com/ec2/instance-types/t3/) `t3.micro` at **$0.0104/hour** and `t3.small` at **$0.0209/hour**. [AWS lists](https://aws.amazon.com/ebs/volume-types/) `gp2` at **$0.10/GB-month** and [public IPv4](https://aws.amazon.com/vpc/pricing/) at **$0.005/hour**. The target layout has four `t3.small` instances, one `t3.micro`, 48 GB of `gp2`, and one public IPv4. [AWS bills gp2 storage for the provisioned time until release](https://aws.amazon.com/ebs/pricing/).

For one session in which all resources are created, run for `h` hours, and then deleted, the approximate cost is:

`h × (4 × $0.0209 + $0.0104 + $0.005 + 48 × $0.10 / 730) ≈ h × $0.106`

| Time from creation to deletion | Estimated EC2 + EBS + public IPv4 |
| ---: | ---: |
| 4 hours | $0.42 |
| 8 hours | $0.84 |
| 24 hours | $2.53 |

The user-reported balance was **$19.90 remaining** on 2026-11-29. Under this create-test-delete workflow, several short test and benchmark sessions should cost far less than the full credit balance. The estimate excludes S3 storage and requests, cross-AZ transfer, temporary replacement instances, and other lab resources. Measure the whole deployed interval, including bootstrap and teardown, not only the benchmark itself. If the infrastructure is merely stopped and the EBS volumes remain, storage continues to accrue charges until those volumes are deleted. A versioned S3 artifact bucket also needs its object versions removed before CloudFormation can delete the bucket.

During the normal M3 deployment and benchmark work, observe broker memory, free disk, connectivity, current instance count, and credit use. This is part of verifying the deployed system, not a separate pre-deployment task.
