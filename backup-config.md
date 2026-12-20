# Backup configuration

We chose a daily snapshot rule for the web server and database. The rule sends both types of recovery points to the same regional vault so the team can locate them during the drill.

| Setting | Value |
| --- | --- |
| Region | N. Virginia (`us-east-1`) |
| Vault | `Primary-Backup-Vault` |
| Plan | `Primary-Backup-Plan` |
| Rule | `Daily-Backup-Rule` |
| Schedule | `cron(30 0 ? * * *)` in `Asia/Riyadh` |
| Start window | 00:30 to 08:30 Kuwait time, 480 minutes |
| Completion limit | 10,080 minutes (7 days) |
| Expiration | After 7 days in warm storage |
| Additional features | No cold storage transition, copy rule or continuous backup |

The start window allows the job to begin later than 00:30. The completion limit controls how long the job can run. Retention controls how long to keep the recovery point. Record the actual recovery point timestamp for the drill.

## Cost and scope

Seven days follows [AWS guidance on warm retention](https://docs.aws.amazon.com/aws-backup/latest/devguide/troubleshooting.html) for incremental backups where available. Storage costs depend on the data protected. The tag filter and lifecycle help manage spending within the team's $50 budget.

The [console export](backup-plan.json) records the rule and its original signature. The [template](Member2-Backup.yaml) adds the vault and resource assignment from the console configuration. Deploy only the YAML. The recovery AZ is selected during recovery.
