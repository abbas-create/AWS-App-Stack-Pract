# CSC492 Option 5 — Member 3: Storage & Database Resilience

## Scope and test evidence

The personal Learner Lab test in us-east-1 used:
- S3 primary: `csc492-fahad-primary`; replica: `csc492-fahad-replica`.
- Versioning on both buckets, SSE-S3 encryption, blocked public access, same-region replication using the existing LabRole. The tested 41-byte text object appeared in both buckets. Only new objects were tested.
- RDS MySQL `csc492-primary-db`, db.t3.micro, Single-AZ us-east-1a, 20 GiB storage, automated backups (1 day), no public access.
- Point-in-time restore created `csc492-dr-db` in us-east-1b; the console showed both database instances Available.

This was an infrastructure restore demonstration. Actual SQL row recovery, application reconnection, automatic failover, measured RTO/RPO, and the production deployment were not verified. Member 4 must conduct the coordinated production drill. Do not describe the PITR method as automatic RDS Multi-AZ failover: PITR creates a new DB instance and endpoint.

## Deployment by the production owner

Deploy only in us-east-1 using your own active Learner Lab identity and your team's agreed budget. AWS account IDs and subnet/AZ mappings belong to each account. Never upload credentials, tokens, passwords, .pem files, or credential-bearing screenshots.

### S3 configuration

1. Review `s3-replication.yaml`. It creates two new private and versioned S3 buckets with SSE-S3 and replication to the replica bucket. Bucket names include the production account ID; the personal test names are not reused.
2. Verify the existing LabRole can be assumed by S3 and allows reading source versions and writing replicas. The role is not created by this template. If CloudFormation permissions or role trust prevent deployment, reproduce the already-tested console configuration and ask the instructor about the sandbox restriction rather than creating new IAM roles.
3. Review the CloudFormation change set before execution. In an authenticated AWS CLI session:

   ```bash
   aws cloudformation validate-template --template-body file://s3-replication.yaml --region us-east-1
   aws cloudformation deploy --template-file s3-replication.yaml --stack-name csc492-member3-storage --region us-east-1 --no-execute-changeset
   ```

   Review the proposed resources in the CloudFormation console and execute the change set there. If required and permitted, use the existing LabRole as the CloudFormation execution role.

4. Use the stack Outputs to locate both buckets. Upload a small new text file to the primary bucket only. Verify replication status Completed on the source object and Replica on the destination object, and compare file content. Replication is asynchronous and may take time. Do not enable Replication Time Control, metrics, or batch replication unless approved.
5. Save screenshots for the implementation log. S3 buckets are regional, not tied to a specific AZ.

### Database recovery configuration

Member 1 owns the primary database. Do not provision an additional production primary database. Share the source DB identifier, private DB subnet group (with us-east-1a and us-east-1b), VPC security groups and agreed engine with Member 3. Security groups should permit the DB port only from the application security group; do not expose the DB to the internet.

In an authenticated Bash/AWS CLI session, replacing the sample identifiers with the actual production identifiers:

```bash
bash rds-resilience.sh status YOUR_PRIMARY_DB
# Only if automated backups are disabled; this may require downtime and is
# scheduled by default. Review the production owner's pending modifications.
bash rds-resilience.sh enable-backups YOUR_PRIMARY_DB
# Once a recovery point exists and the team approves the failover drill:
bash rds-resilience.sh restore YOUR_PRIMARY_DB YOUR_DR_DB
bash rds-resilience.sh status YOUR_DR_DB
```

The restore is explicit, not a continuous standby. It creates a new billable instance using the existing primary subnet group/security groups and parameter group. Storage size is inherited by the restore; verify settings and costs before executing, especially if production storage exceeds the 20 GiB test. Inspect the restored instance configuration, including backup retention, autoscaling, database monitoring and custom option groups; keep optional paid features off unless required.

For the production drill, Member 1 should insert known sample application data before the chosen recoverable time. Member 4 should record timestamps, verify the restored data on a private-network application/database client, update the app's DB endpoint to the restored instance if approved, and confirm service health. Record RTO and RPO from actual measurements, not estimates. PITR does not automatically redirect application connections.

## Budget / cleanup

The production team must stay below $50 total; check the Vocareum budget tracker and capture required milestones. Short test windows, micro instances, 20 GiB storage and small S3 test objects limit cost, but Learner Lab credit/free-tier treatment must be checked. Stop or remove only your own temporary test RDS instances after evidence collection. Stopped RDS instances still incur storage/backup charges and restart automatically after seven days. Confirm any test data can be discarded before deleting; review final snapshot and retained-backup settings to avoid unnecessary ongoing storage. Do not delete production or teammate resources. For CloudFormation stack cleanup, empty both versioned test buckets (including object versions and delete markers) only after owner approval.

## Documentation

- [AWS S3 replication requirements](https://docs.aws.amazon.com/AmazonS3/latest/userguide/replication-requirements.html)
- [CloudFormation S3 replication rule](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-properties-s3-bucket-replicationrule.html)
- [Amazon RDS point-in-time recovery](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_PIT.html)
- [AWS CLI point-in-time restore](https://docs.aws.amazon.com/cli/latest/reference/rds/restore-db-instance-to-point-in-time.html)

The files reproduce the documented console settings with account-specific naming and network discovery. They have been checked locally for syntax, not executed in AWS. The production owner must validate the CloudFormation template and perform the deployment and test in the designated lab.
