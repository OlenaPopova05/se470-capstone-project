# Milestone 2 artifact bucket

[`artifacts.yaml`](artifacts.yaml) creates a private S3 bucket for deployment packages. CloudFormation generates a globally unique bucket name and exports it as `CapstoneArtifactBucketName`. The template blocks all public access, uses S3-managed encryption (SSE-S3), and enables S3 Versioning so older versions of an overwritten package can be recovered.

The GitHub Actions deployment workflow creates or updates this stack as `capstone-artifacts` in `us-east-1`, reads its `ArtifactBucketName` output, and uploads the application archive to `releases/current.tar.gz`. A repeated upload creates a new S3 object version. The application template fetches this package at first boot and after deployment restarts.

In the AWS Academy sandbox on 19 November 2026, `capstone-artifacts` and its `ArtifactBucket` resource reached `CREATE_COMPLETE`. Stack Outputs confirmed the `CapstoneArtifactBucketName` export, and the S3 bucket Properties page showed Bucket Versioning as **Enabled**. Read the generated bucket name from the export rather than hard-coding it in deployment files.

The private shard subnets reach S3 through the Gateway Endpoint in the network stack. The endpoint provides routing; the EC2 instance profile must separately have permission to read the object. Confirm that this lab allows CloudFormation to create the bucket and attach the existing `myS3Role` instance profile to EC2 before relying on the delivery flow.

To delete the artifact stack after packages have been uploaded, empty the bucket first, including every object version and delete marker. Deleting only the current visible objects is insufficient in a versioned bucket; CloudFormation cannot delete a non-empty S3 bucket.
