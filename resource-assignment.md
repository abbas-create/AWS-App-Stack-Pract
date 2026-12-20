# Selecting the project resources

The assignment `Primary-Backup-Resources` uses the existing `LabRole` in the account deploying the stack. CloudFormation resolves the account and region at deployment. The template creates no IAM users or roles.

## Apply the source tags

Confirm the source IDs with Abbas. In each resource’s Tags section add key `Backup` with value `Enabled` and save. Apply the tag to the instance itself.

| Console location | Target | Expected coverage |
| --- | --- | --- |
| EC2 → Instances | Web Server | EC2 recovery point including attached EBS volumes |
| RDS → Databases | primary-database | RDS DB instance snapshot |

The comparison is case-sensitive. Any other EC2 or RDS DB instance with the same tag in this account and region also qualifies. Review existing tags before deployment. Adding a tag to the vault or stack does not select the source instances.

Inspect the EC2 Storage tab and record attached volume IDs for verification. The plan avoids a second selection for those volumes. Detached volumes require a separate decision.

## Permissions

Verify that the production LabRole trusts `backup.amazonaws.com`. A trust entry alone cannot demonstrate successful snapshot creation. If a job fails, record its error for the lab administrator. Leave course-managed policies unchanged.

[Resource selection](https://docs.aws.amazon.com/aws-backup/latest/devguide/assigning-resources-console.html) · [EC2 and EBS coverage](https://docs.aws.amazon.com/aws-backup/latest/devguide/working-with-supported-services.html)
