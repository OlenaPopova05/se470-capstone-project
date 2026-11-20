# Milestone 2 application infrastructure

[`application.yaml`](application.yaml) defines a separate CloudFormation stack with one public Coordinator instance and two private shard instances. It imports `CapstoneVpcId`, `CapstonePublicSubnetId`, `CapstonePrivateSubnet1Id`, and `CapstonePrivateSubnet2Id` from the Milestone 1 network stack. Deploy both stacks in the same AWS account and Region.

## Parameters

- `AmiId`: an AWS Academy-approved x86_64 Linux AMI ID. Confirm that its root snapshot fits the 8 GiB volume configured in the template.
- `RootDeviceName`: the chosen AMI's root device name; the default is `/dev/xvda`. Check the AMI details before deployment.
- `ClientCidr`: the IPv4 range allowed to call the Coordinator, preferably the demo machine's public address with `/32`.
- `RunnerCidr`: current GitHub Actions runner IP with `/32`, used for deployment checks.
- `InstanceType`: defaults to `t3.micro` for all three instances; `t2.micro` is also permitted. The first AWS deployment with `t3.nano` failed because the kernel killed `dnf` for lack of memory during bootstrap.
- `InstanceProfileName`: name of the existing EC2 instance profile, default `myS3Role` in the current lab.
- `ArtifactKey`: S3 key of an archive produced by `build_artifact.sh`; the workflow uses `releases/current.tar.gz`.
- `ArtifactRevision`: unique value in user data for each deployment. Changing it causes CloudFormation to restart the EBS-backed instances.

The stack creates exactly three EC2 instances with 8 GiB `gp2` root volumes. The Coordinator has a public IP and accepts client traffic on TCP 8080. Each shard has only a private IP and accepts TCP 8081 from the Coordinator security group. Shards can call the Coordinator's private TCP 8080 to register. No NAT Gateway, load balancer, or IAM resources are created; each instance attaches the existing instance profile.

## Automatic startup

At first boot, EC2 user data downloads the prebuilt archive from the bucket exported by `capstone-artifacts` and installs a `kvstore-refresh` service. The refresh service downloads the current archive from S3 on each subsequent boot, installs Python 3.11 and pip from Amazon Linux repositories, installs application dependencies from bundled wheels without contacting PyPI, and prepares the `kvstore` service. The application service restarts automatically if it exits. Each shard uses IMDSv2 to discover its private IP and registers with the Coordinator over the VPC. If the Coordinator is still starting, systemd retries the shard service after five seconds.

| Process | Runtime settings |
| --- | --- |
| Coordinator | `STORAGE_MODE=sharded`, `HOST=0.0.0.0`, `PORT=8080` |
| Shard 1 | `SHARD_ID=shard-1`, `HOST=0.0.0.0`, `PORT=8081`, `COORDINATOR_URL=<CoordinatorInternalUrl>`, `SHARD_ADDRESS=<ShardOneInternalUrl>` |
| Shard 2 | `SHARD_ID=shard-2`, `HOST=0.0.0.0`, `PORT=8081`, `COORDINATOR_URL=<CoordinatorInternalUrl>`, `SHARD_ADDRESS=<ShardTwoInternalUrl>` |

CloudFormation can report `CREATE_COMPLETE` before user data finishes. Check `/var/log/cloud-init-output.log`, `systemctl status kvstore-refresh`, and `systemctl status kvstore` if the API does not respond after instances start. Records and table registrations live only in memory, so replacing or restarting instances loses them.

## Milestone 2 deployment note: S3 artifact delivery

The network template now defines an S3 Gateway Endpoint for `PrivateRouteTable`, which is shared by both private shard subnets. This gives those subnets a route to S3 without a NAT Gateway or public shard IPs. It does not provide internet access to GitHub or PyPI, so package the application and its compatible Python dependencies before uploading the artifact to S3.

AWS Academy findings (19–20 November 2026): the `myS3Role` role and instance profile exist, and the `AccessS3Bucket` policy grants `s3:*` on `*`. The `capstone-network` stack and its `S3GatewayEndpoint` resource reached `CREATE_COMPLETE`; all four network exports are present. The `capstone-artifacts` bucket reached `CREATE_COMPLETE` with Versioning enabled. The application stack successfully attached `myS3Role` to all three EC2 instances, confirming effective role-passing permission for this deployment. The GitHub Actions workflow authenticated with the temporary lab credentials, delivered the artifact through S3 to the private shards, and brought the Coordinator and both shards online. The deployment therefore uses a prebuilt archive in S3, an S3 Gateway Endpoint for the private subnets, and the existing instance profile.

AWS console checks on 20 November 2026 confirmed that both `t3.micro` shards have no public IPv4 address. Their security group's only inbound rule allows TCP 8081 from the Coordinator security group. Both private subnets (`10.0.2.0/24` and `10.0.3.0/24`) are associated with `capstone-private-rt`; its only routes are `10.0.0.0/16 → local` and the S3 prefix list → S3 Gateway Endpoint. It has no default route to an Internet Gateway or NAT Gateway. The Coordinator was reachable on its public port 8080, and CREATE, READ, EXISTS, and DELETE succeeded through it. The CloudFormation `capstone-application` stack and all three EC2 resources reached `UPDATE_COMPLETE` after deployment updates.

## GitHub Actions deployment

The [`deploy-m2.yaml`](../../.github/workflows/deploy-m2.yaml) workflow runs manually while the AWS Academy lab is active. It checks templates and shell scripts, builds Linux x86_64 wheels for Python 3.11, deploys the network and artifact stacks, uploads the archive to the versioned bucket, deploys the application stack, and checks Coordinator health and sharded read routing. The read check creates only table metadata and leaves ring membership unlocked.

1. Commit and push the workflow and infrastructure files to the repository's default branch. In GitHub repository **Settings → Secrets and variables → Actions**, set `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_SESSION_TOKEN` from the current AWS Academy session. These credentials expire; update all three after restarting the lab. Never commit them.
2. In GitHub **Actions → Deploy Milestone 2 to AWS Academy → Run workflow**, enter the Amazon Linux 2023 x86_64 AMI ID, your public IPv4 address with `/32` as `client_cidr`, and the AMI root device name. Confirm the selected instance type and that the AMI root snapshot fits the template's 8 GiB volume.
3. Wait for the workflow. If a future run fails to attach `myS3Role`, inspect `capstone-application` stack Events for the denied action. The workflow's success summary includes the current Coordinator URL.
4. Use the request examples in the repository root README to test CREATE, READ, EXISTS, and DELETE. The workflow's readiness check does not create records; your first CREATE locks ring membership as designed for M2.

The S3 endpoint supplies a network path; the instance profile supplies S3 permissions. Both were exercised by the successful AWS deployment. Commit `cba10a2` changed the application IaC and workflow defaults from `t3.nano` to `t3.micro`; a subsequent CloudFormation run updated the application stack. Commit `ff225cd` fixed service startup after EC2 reboot, and the following workflow run deployed that application change successfully. On every workflow run, uploading to the same S3 key creates a new object version, and changing `ArtifactRevision` restarts the EC2 instances. `kvstore-refresh` downloads the current version on boot. This resets all in-memory tables and records, and the Coordinator's public IP can change after the stop/start. The workflow reads its current IP before checking health.

## Validation

Run local static validation from the repository root:

```sh
.venv/bin/cfn-lint infra/application/application.yaml
```

Future AWS-side validation and deployment runs require an active AWS Academy session.
