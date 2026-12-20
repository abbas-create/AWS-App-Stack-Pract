# Production deployment

Abbas deploys this module once in the designated production Learner Lab. Ali’s development account already contains the manually configured vault and plan.

## Before creating the stack

1. Check the Vocareum budget bar against the shared $50 cap. Include running services and leave room for the recovery drill. Save the required budget checkpoints at $10, $25 and $40 as they occur.
2. In N. Virginia, confirm the existing EC2 instance, attached volume IDs and available RDS database. Check the RDS maintenance window against the [backup window](backup-config.md).
3. Check AWS Backup service opt-in for EC2, EBS and RDS. Verify LabRole and review [existing resource tags](resource-assignment.md).
4. Look for an existing stack, vault or plan with the same names. If one exists, inspect it before proceeding. Avoid duplicate schedules and name conflicts.

## Create the stack

1. Open CloudFormation in `us-east-1`. Choose **Create stack**, then select an existing template and upload [Member2-Backup.yaml](Member2-Backup.yaml).
2. Use stack name `CSC492-Member2-Backup`. Select the course-provided LabRole for stack operations as required by the lab. Leave stack tags empty.
3. Review the three resources, then submit. If the stack fails, capture the earliest failed event and check for a retained vault before retrying.
4. After `CREATE_COMPLETE`, verify the PlanId and VaultName outputs. Inspect the daily rule and assignment in AWS Backup.
5. Follow [resource assignment](resource-assignment.md) to tag both approved sources. Continue to [verification](verification.md).

## After the drill

Confirm with Member 4 that recovery evidence is complete before cleanup. Remove the project tags added for this exercise when no more backups are required. Check pending jobs and end the lab session. The template retains the vault during stack deletion. Review storage charges until backups expire and remove the empty vault only after team approval.
