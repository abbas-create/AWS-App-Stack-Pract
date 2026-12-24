# Member 4 failover runbook

Use a dedicated, empty AWS Academy Learner Lab in `us-east-1` with permission to create and delete the entire test setup. **Never run this procedure against production or shared infrastructure.** The drill consumes lab credit.

First restore a private MySQL copy in `us-east-1b` and verify the records. Then stop Apache on the `us-east-1a` web host and observe automatic routing through an internal Application Load Balancer (ALB). Both healthy hosts can serve reads before the fault. The restored database is a fixed copy. Keep writes paused after seeding. This exercise measures web recovery with data already staged. It does not simulate a full AZ failure or an automatic RDS promotion.

## 1. Check the lab and prepare one run

Use Bash, Python 3.11 or later, a current Boto3 installation and your own temporary Learner Lab session configured for the AWS SDK. Open the AWS console in N. Virginia. Check the account ID, remaining budget and session time. Agree on recovery targets before the drill. Allow time for cleanup, which can take 25 minutes. The script blocks new deployment and drill phases 90 minutes after starting. It does **not** automatically shut resources down.

Start in the root of the team checkout containing all four members' files. Run the following once in one shell. Enter the 12-digit lab account ID from the console when prompted.

```bash
cd Member4-DR-Failover
python3 -B -m unittest discover -v
python3 -c 'import boto3'
read -r -p 'Learner Lab account ID > ' ACCOUNT
RUN=$(python3 -c 'import secrets; print("m4-" + secrets.token_hex(4))')
printf 'Keep this run name for cleanup  %s\n' "$RUN"
phase() {
  python3 -B lab.py "$1" --account "$ACCOUNT" --run "$RUN" --team ..
}
phase preflight
```

Preflight reads AWS configuration and checks the team files. Require `ready`, the correct lab role, default subnets in both zones, two free private subnet ranges and the required AWS Backup service opt-ins. Review the reported role trust for EC2, AWS Backup and S3. Stop on a permission failure, changed source file, existing workload, conflicting vault or uncertain ownership. Do not change shared IAM roles to bypass a failure.

Keep the run name, `private/<run>.json` and the event log `private/<run>.jsonl` on the same trusted machine. Never commit them. If your shell closes, return to this directory, renew the same account session, set `ACCOUNT` and `RUN` to their original values and redefine `phase`. Do not generate a new name or rerun `start`.

## 2. Build the isolated source and verify backups

Run **one phase at a time**. Repeat `phase status` between steps until each condition holds. Stop on a failed command or rollback event. Check CloudFormation events and Systems Manager (SSM) command status before retrying anything that creates resources or writes data.

| Command | What to verify before continuing |
|---|---|
| `phase start` | Costs begin. Wait for `storage`, `backupplan` and `base` to show `CREATE_COMPLETE`. Check that the private 1a MySQL source is available. |
| `phase replicate` | Allow 15 minutes for versioning after both buckets are created. Continue the other steps while you wait. Repeat this check until `verified` is true. The script uploads `proof.txt` once, checks the replica contents and verifies both statuses. |
| `phase primary` | Wait for the 1a web host to show `online` in SSM. |
| `phase seed` | Run once. Expect `source_read` with six rows, including the new marker. Save the UTC acknowledgment. Freeze all further writes. |
| `phase backups` | Request on-demand EC2 and RDS backups in `Primary-Backup-Vault`. The scheduled plan is separate. You can begin the restore once the source is available and its restore window includes the marker. |
| `phase points` | After the jobs finish, confirm two completed recovery points and one completed EBS snapshot. Save the vault screenshot before cleanup. |

The hosts use public IPv4 for outbound package and AWS access. Only the ALB can reach their HTTP port. SSM requires the existing lab profile, encrypted parameter access and working outbound HTTPS. The setup helper repairs Member 1's displaced PHP query in the staged copy, validates TLS and checks the local page using a read-only MySQL user. The temporary configuration lives in memory under `/run`. Avoid rebooting the hosts.

## 3. Stage the recovery data and web host

1. Use `phase status` until the source is available and its `last_restore` time is at or after the marker acknowledgment. Run `phase restore` once. Save the `pitr_requested` timestamp and the chosen restore point. This uses RDS point-in-time recovery (PITR), independently of the AWS Backup jobs.
2. Wait for the private 1b database to become available. Record that time. Run `phase standby` and wait for the second host to be online. Delaying this launch reduces running time.
3. Run `phase compare` once. Require `recovery_read` with six rows and `matched` true. The marker and digest of every displayed field must match the source. The interval from restore request to verified read includes host preparation and operator waits.
4. Run `phase alb` last to limit ALB charges. Wait for `CREATE_COMPLETE` and two healthy targets in `phase status`. The 1b host probes the private ALB. The health check requests `/index.php` every 10 seconds and requires two consecutive failures to mark a host unhealthy.

## 4. Run and document the fault

Open the target group's **Targets** tab before starting. Check that the two registered instances belong to this run and that SSM access works independently of Apache.

**Running the following command stops Apache on the primary automatically.** Keep the terminal open until failback finishes.

```bash
phase drill
```

The controller checks clock synchronization and samples both AZs. It arms a five-minute restart timer on 1a, stops only Apache, and leaves routing unchanged. Look for 1a unhealthy and 1b healthy. Three consecutive HTTP 200 reads from 1b must match the marker and all rows while the primary is excluded. The script then starts Apache again. Require `failback_confirmed`, both targets healthy and `measured` before reporting success.

Capture dated screenshots of the backup jobs and recovery points, S3 replication states, both RDS zones, ALB health before, during and after the fault, and the measured output. Use the event log if the brief transition passes before the console refreshes. Redact account details, endpoints, identifiers, credentials and raw records before sharing.

- **Recovery time** uses `rto_confirmed_dr_s` from the host's stop request through the third matching DR response. Report `failed_samples` separately. Zero observed failures cannot rule out a brief interruption.
- **Recovery point** uses `restore_point_age_s` at the fault, the surviving marker age range from `ack_age_s` to `marker_age_upper_bound_s`, and the observed missing-row count. Matching frozen records cannot establish a zero-second RPO for ongoing writes.

## 5. Recover and remove the drill resources

If standby health drops, data differs, the controller disconnects or a command times out, treat the result as unconfirmed. Check for a pending stop command. Through SSM on the verified 1a host, run `sudo systemctl start httpd` and `sudo systemctl is-active httpd` if automatic recovery did not finish. Verify both targets are healthy again. Preserve the evidence and keep the two copies isolated from writes.

**Cleanup permanently removes the disposable data and its recorded backups.** Confirm the run name, ownership and saved evidence. Run cleanup promptly after success or partial deployment.

```bash
phase cleanup
```

Wait for `cleanup_verified`. If cleanup reports an issue, review each remaining component, preserve unknown resources and rerun cleanup with the same state after resolving the issue. Check CloudFormation, EC2 and EBS, the ALB, RDS and snapshots, AWS Backup, S3 and Parameter Store for leftovers. Record the closing budget and end the lab. Billing may update later.

For an **existing team environment**, use `python3 inspect_lab.py` with AWS CLI v2 for a read-only inventory. The deployment and cleanup phases above are designed exclusively for the empty lab.
