# Member 4 · Live failover results

**24 December 2026 UTC · AWS Academy Learner Lab · us-east-1**

Automatic web failover succeeded. We stopped Apache in `us-east-1a` and confirmed three consecutive reads from `us-east-1b` **25.56 seconds** after the stop request. We restarted Apache and verified both zones served the same six records again.

## Recovery measurements

| Observation | Result |
|---|---|
| Web recovery time, measured against the RTO | **25.564 seconds** from stop request to third verified 1b response |
| Age of the restored point at failure, used for RPO assessment | **20 minutes 55.749 seconds** |
| Record comparison | 6 of 6 rows matched, including the committed marker |
| Requests between the stop request and confirmation | 24 sampled, 13 HTTP 200 and 11 HTTP 502 |
| Restore request to RDS Available | 11 minutes 4.395 seconds, including polling |
| Restore request to verified application read | 14 minutes 50.924 seconds, including web host preparation |

We froze writes before restoring the database. The chosen recovery point was 22:47:10 UTC. It included the last test transaction, acknowledged at 22:46:55.467580 UTC. We observed no missing or changed rows. The restored copy could miss later writes, so the test cannot establish zero data loss for an active writer. No numeric recovery objectives were supplied for a pass or fail comparison.

## Drill sequence

| UTC | Observation |
|---|---|
| 22:50:05.099 | Requested the private MySQL restore into 1b using the latest point observed after the marker. |
| 23:01:09.494 | RDS reported the 1b instance available. |
| 23:04:56.025 | The read-only application returned the same ordered student records on the restored copy. |
| 23:08:02.305 | Both registered targets were healthy. We verified a matching read through the ALB from each zone. |
| 23:08:05.749 | Requested Apache stop on the primary after arming a five-minute restart timer. |
| 23:08:06.818 | Apache confirmed it stopped. Some requests returned HTTP 502 while health checks converged. |
| 23:08:29.008 | The observer first saw 1a unhealthy and 1b healthy. |
| 23:08:29.312 to 23:08:31.312 | Three consecutive HTTP 200 responses from 1b matched the marker and every displayed field. |
| 23:09:12.457 | Apache restarted after a 40-second evidence capture pause. This pause came after the timed recovery. |
| 23:09:30.478 | Both targets were healthy and the application responded correctly from both zones. |

See the [timestamped requests](requests.csv). We sampled the private ALB using fresh connections, verified the serving zone through an EC2 metadata-based response header, and checked the target states before and after the final three reads. Times include health checks, observation cadence and command delivery. The recovery time measures confirmation of a stable read path. The site did not fail every request for that entire interval.

## Backup and storage

- The team’s daily plan was deployed with `LabRole`, 00:30 Asia/Riyadh and seven-day retention. We used on-demand jobs for this short test. We did not wait for a scheduled run.
- The EC2 and RDS recovery points completed in `Primary-Backup-Vault`. The EC2 backup included a completed encrypted 8 GiB EBS snapshot. The database copy used RDS point-in-time recovery.
- Both S3 buckets had versioning enabled. The uploaded `proof.txt` progressed from `PENDING` to `COMPLETED`. The second bucket reported `REPLICA` and its content matched.

We simulated a web service failure on one server. The primary database remained available. The 1b database was restored ahead of time. Automatic RDS promotion, write failover and an entire AZ outage were outside the test.

## Cleanup

All four temporary CloudFormation stacks reached `DELETE_COMPLETE`. At 23:16:42 UTC we confirmed zero remaining instances, volumes, images, snapshots, load balancers, target groups, drill buckets, backup plans, drill vaults or drill parameters. RDS automated snapshots took a few minutes to disappear. The recovery points were deleted after verification to limit costs.

[Repeat the drill and clean up](RUNBOOK.md)
