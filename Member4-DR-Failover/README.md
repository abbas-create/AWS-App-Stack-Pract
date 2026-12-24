# Member 4 · Disaster recovery drill

CSC492 • Option 5 • N. Virginia (`us-east-1`)

[Drill results](REPORT.md) · [Step-by-step runbook](RUNBOOK.md) · [AWS setup](lab.py) · [Failover test](drill.py) · [Cleanup](cleanup.py)

## What we tested

We used the team’s student website to check whether an internal Application Load Balancer could keep serving the same records when the primary web service stopped. Both web hosts accept HTTP only from the load balancer. The observer runs on the recovery host and sends each request through the load balancer.

| Component | Primary, us-east-1a | Recovery, us-east-1b |
|---|---|---|
| Web | Amazon Linux 2023, Apache and PHP | Same software on a separate EC2 instance |
| Data | Private MySQL source with automated backups | Private MySQL copy restored to a recorded time |
| Verification | Five sample students and one committed marker | Same marker and all six rows checked field by field |

Both healthy hosts can receive reads. We freeze writes before the restore because the copy does not receive later updates. Stopping Apache simulates a web failure in the primary zone. We measure automatic web routing and time the earlier database restore separately. The drill does not demonstrate automatic database promotion, write recovery or a full zone outage.

## Team files used

The scripts read the team checkout at revision `f84d3be`. Keep the folders together. Run preflight again if anyone changes a dependency and review the file hashes before updating them.

- [Member 1](../Member1-Primary-Stack/) supplies `user-data.sh`, `database.sql` and `index.php`. The downloaded PHP query has two displaced lines. [app_setup.py](app_setup.py) repairs the staged copy, uses verified TLS and UTC, and checks PHP syntax. We identify the responding zone from EC2 metadata because the page has a fixed primary label.
- [Member 2](../Member2-Backup.yaml) supplies the vault, scheduled plan and assignment for resources tagged `Backup=Enabled`. On-demand jobs test recovery points during the short lab session.
- [Member 3](../Member3-Storage-DB-Resilience/member-3/) supplies the S3 replication template and MySQL recovery settings. We pass the latest observed restore time explicitly to the AWS SDK so the age of the copy can be calculated.
- Member 4 supplies the [temporary database and security groups](base.yaml), [internal load balancer](alb.yaml), [transaction marker](marker.sql), [host controls](web_host.py) and [HTTP checks](probe.py). The controller discovers the operator’s local resource IDs. It never imports a teammate’s credentials or account configuration.

## Repeat the drill

Use the [runbook](RUNBOOK.md) in an empty, authorized course account. Deployment incurs charges. Review the budget and leave time for cleanup. Never run the disposable setup against an existing production stack.

To run only the offline checks from this folder, use Python 3.11 or later.

```sh
python3 -B -m unittest discover -v
```

This folder contains the current source. The older ZIP in the repository root predates the live exercise. Keep local state, credentials and unredacted evidence out of Git.
