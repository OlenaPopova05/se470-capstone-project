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

During the combined run, capture the deployed EC2 count and observed session cost when available, successful S3 artifact retrieval, private metrics and broker-health scrapes, and receipt of firing and resolved notifications in Slack `#capstone-alerts`. Record any denied action or unreachable endpoint with the step that produced it.

## 2026-12-10 live checks

- AWS CloudFormation reported `CREATE_COMPLETE`. EC2 reported six running instances for the capstone stack. The Coordinator is a `t3.micro`, and the three replica hosts, Kafka broker and monitoring host are `t3.small`.
- The live Coordinator returned HTTP 200 for health and readiness. Public record operations and table grants passed the [AWS MCP checks](../../docs/evidence/m4-mcp-aws-20261210.md).
- The monitoring refresh journal recorded successful S3 downloads of both the monitoring archive and the receiver file. The bootstrap exited with status 0, and file metadata confirmed receiver mode `0400` with owner UID `65534`.
- The monitoring refresh service was active and Docker reported all four monitoring services running. Prometheus listed all eight targets up. The Kafka probe returned `1`, both shards reported three ready replicas, and Grafana served the provisioned nine-panel dashboard through the operator tunnel. See the [evidence index](../../docs/evidence/m4-aws-20261210/README.md).
- Grafana loaded the updated 19-panel dashboard in place. Historical query verification retained the existing Prometheus service and samples. The final dashboard includes the observed event annotations for all three live experiments. See the [dashboard query evidence](../../docs/evidence/m4-aws-20261210/grafana-dashboard-historical-verification.json) and [annotated session layout](../../docs/evidence/m4-aws-20261210/grafana-session-dashboard.json).
- Slack received firing and resolved notifications for Host C node loss, high READ p99 and replication lag. Alertmanager reported no Slack notification failures. After the exercises, Prometheus observed eight targets up, a successful Kafka health probe and no active alert instances. See the [alert evidence](../../docs/evidence/m4-aws-20261210/README.md#visual-evidence-checklist).
- The exact Learner Lab credit consumption is pending until the session's usage is reflected in the lab dashboard.
