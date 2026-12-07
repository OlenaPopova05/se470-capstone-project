# Milestone 4 AWS Academy verification

**Session:** 2026-12-07 · `us-east-1` · AWS CLI profile `Academy`

| Check | Observed result |
| --- | --- |
| Session identity | AWS STS authenticated the configured Academy profile as the `voclabs` assumed role. |
| EC2 inventory | Zero instances in pending, running, stopping or stopped states. AWS Service Quotas returned 256 Standard On-Demand vCPUs. The M3 feasibility review records a separate nine-instance Academy limit. The M4 template targets six EC2 instances. |
| Capstone resources | No capstone VPC, artifact bucket, CloudFormation exports or application stack were present. |
| Templates | AWS CloudFormation accepted the network, artifact bucket and application templates through `ValidateTemplate`. |
| Compute and VPC permissions | `CreateVpc` and `RunInstances` returned `DryRunOperation`. The instance request included `t3.small`, 12 GiB gp2, required IMDSv2 and `myS3Role`, using a default subnet for the authorization check. IAM confirmed that the instance profile exists. EC2 returned one regional key pair. |
| Network permissions and offerings | `CreateInternetGateway`, `CreateSecurityGroup` and `CreateVpcEndpoint` returned `DryRunOperation`. The security-group and S3 endpoint checks used the default VPC. EC2 advertised the regional S3 Gateway endpoint and listed `t3.micro`, `t3.small` and `t3.medium` in `us-east-1`. Regional offerings do not establish launch capacity in a particular Availability Zone. |
| Session cost | The planned six-host deployment is about $0.54 for four hours at the rates used in the delivery guide, before storage requests and transfer. AWS Budgets returned no budget entries for this account. The Academy credit balance and a deployed session's cost remain unverified. |

The checks above created no AWS resources. DryRun confirms the caller's authorization for those requests. CloudFormation resource creation and the monitoring instance's S3 access require testing with the deployed stacks.

## Combined deployment and verification

Continue implementation and local verification with the lab resources absent. Once the M4 listeners and monitoring configuration are ready, dispatch the existing workflow once with `enable_m4_monitoring`. It provisions the network and artifact stacks, uploads the artifacts, then deploys the application and monitoring host together. Before dispatch, refresh the temporary Academy credentials in GitHub Actions and confirm the AMI, key pair and matching SSH private key, operator CIDR, repair token and `M4_RECEIVER_URL`. The local `Academy` profile is available to local AWS CLI commands. The GitHub runner uses repository secrets. Check remaining credits in the Learner Lab interface. See the [monitoring delivery guide](../../infra/monitoring/README.md).

During the combined run, capture the deployed EC2 count and observed session cost when available, successful S3 artifact retrieval, private metrics and broker-health scrapes, and receipt of firing and resolved notifications at the configured HTTPS receiver. Record any denied action or unreachable endpoint with the step that produced it.
