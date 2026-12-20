# CSC492 · Member 2 · Centralized Backup

**Ali Alramadan** · Option 5 · Multi-AZ Backup, Disaster Recovery & Automated Failover

This module schedules daily backups of Member 1’s EC2 web server, its attached EBS volumes and the MySQL RDS instance. Member 4 uses the resulting recovery points for the recovery drill in `us-east-1b`.

**Deployment entry point** — [Member2-Backup.yaml](Member2-Backup.yaml). The template creates a vault, a backup plan and a resource assignment in the production account. The team applies the source tags separately.

## Module contents

| File | Purpose |
| --- | --- |
| [Member2-Backup.yaml](Member2-Backup.yaml) | CloudFormation template for the team account |
| [backup-plan.json](backup-plan.json) | Development console export used to compare the schedule |
| [backup-config.md](backup-config.md) | Vault, schedule, retention and cost decisions |
| [resource-assignment.md](resource-assignment.md) | LabRole, resource selection and tagging instructions |
| [deployment.md](deployment.md) | Production setup and cleanup |
| [verification.md](verification.md) | Tests, evidence checklist and recovery handoff |
| [check_config.py](check_config.py) | Offline checks for the template and exported rule |

## Current evidence · 20 December 2026

The development lab showed one rule and one assignment. Its dashboard showed zero completed backup jobs over the preceding 14 days. No successful sandbox backup, production deployment or recovery point has been verified yet.

Start with [deployment](deployment.md) and follow the [verification checklist](verification.md). Keep full-screen console evidence in the course report and credentials out of Git.
