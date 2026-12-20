# Verification and recovery handoff

## Offline checks

From this directory run the following with Python 3. The linter is optional.

```sh
python -m pip install PyYAML
python check_config.py -v
python -m pip install cfn-lint
cfn-lint -r us-east-1 -t Member2-Backup.yaml
```

The tests compare the expected plan, resource scope and IAM role with the YAML and compare schedule fields with the JSON export. They do not verify the AWS signature, access AWS or confirm runtime permissions.

## Live evidence

Keep development and production results separate. Capture full-screen screenshots showing the account ID and N. Virginia region. Use the following criteria to decide when each step is complete.

| Check | Evidence to capture |
| --- | --- |
| Independent sandbox test | In Ali’s lab, use an approved tagged test resource within budget. Record its job and recovery point. Without an eligible source, record the test as pending. |
| Production deployment | CloudFormation stack status CREATE_COMPLETE and AWS Backup plan details |
| Resource coverage | EC2 and RDS source IDs, matching tags, attached volume IDs and LabRole assignment |
| Scheduled execution | AWS Backup → Jobs → Backup jobs. Open each completed job and match its source ID and backup plan ID to the deployment. |
| Recovery points | Vaults → Primary-Backup-Vault → Recovery points. Match each job to its recovery point and record the timestamp and status. |

A last runtime alone does not prove that any source was backed up. If there are no jobs, check the account, region, job filters, exact tags, resource availability and timing. For failed jobs, save the error and check role permissions and maintenance conflicts. Label any on-demand test separately.

## Member 4 handoff

Record the following in the team report before the drill. Keep identifiers in the private report.

| Source | Job ID | Recovery point ID | Creation time with zone | Status |
| --- | --- | --- | --- | --- |
| Web Server | Pending | Pending | Pending | Unverified |
| primary-database | Pending | Pending | Pending | Unverified |

Member 4 should confirm that the selected points remain available through the drill. Record the outage time and latest recovered data timestamp to measure data loss. Record the time service returns to measure recovery time. A completed backup alone does not demonstrate successful restoration.
