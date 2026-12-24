"""Read-only Member 4 inventory. Run locally with Python 3.9+ and AWS CLI v2."""

import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

REGION = "us-east-1"
ZONES = ("us-east-1a", "us-east-1b")


def display(*fields):
    # Some labs include account numbers in resource names. Never print raw CLI errors.
    line = " ".join(str(x) if x is not None else "?" for x in fields)
    print(re.sub(r"\d{12,}", "[redacted]", re.sub(r"[\x00-\x1f\x7f]", " ", line)))


def main():
    incomplete = False

    def fetch(service, operation, key, *args):
        nonlocal incomplete
        command = ["aws", service, operation, "--region", REGION, "--output", "json",
                   "--no-cli-pager", "--no-cli-auto-prompt", *args]
        try:
            result = subprocess.run(command, capture_output=True, timeout=60, check=True)
            rows = json.loads(result.stdout)[key]
            if not rows:
                display("  EMPTY", operation)
            return rows
        except subprocess.CalledProcessError as error:
            match = re.search(rb"error occurred \(([A-Za-z0-9.]+)\)", error.stderr or b"")
            reason = match[1].decode() if match else "check CLI session or connectivity"
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
            reason = "check AWS CLI v2 installation, timeout or response"
        incomplete = True
        display("  UNKNOWN", operation, "-", reason)
        return []

    display("Member 4 |", REGION, "| private inventory only | ? = unavailable")
    display("EC2 candidates (verify application and ownership before any drill)")
    zones = {}
    for reservation in fetch("ec2", "describe-instances", "Reservations", "--filters",
                             "Name=availability-zone,Values=" + ",".join(ZONES),
                             "Name=instance-state-name,Values=pending,running,stopping,stopped"):
        for vm in reservation["Instances"]:
            identifier = vm["InstanceId"]
            zones[identifier] = vm["Placement"]["AvailabilityZone"]
            managed = any(t["Key"] == "aws:autoscaling:groupName" for t in vm.get("Tags", []))
            display(" ", identifier, zones[identifier], vm["State"]["Name"], vm.get("VpcId"),
                    "ASG tag:", managed)

    display("Load balancers and target health")
    for lb in fetch("elbv2", "describe-load-balancers", "LoadBalancers"):
        display(" ", lb["LoadBalancerName"], lb["Type"], lb["State"]["Code"],
                *(az["ZoneName"] for az in lb["AvailabilityZones"]))
        if lb["Type"] != "application":
            continue
        for group in fetch("elbv2", "describe-target-groups", "TargetGroups",
                           "--load-balancer-arn", lb["LoadBalancerArn"]):
            path = group.get("HealthCheckPath", "?").split("?")[0] or "?"
            display("   ", group["TargetGroupName"], group["TargetType"], path,
                    "interval (s):", group.get("HealthCheckIntervalSeconds"),
                    "unhealthy threshold:", group.get("UnhealthyThresholdCount"))
            for health in fetch("elbv2", "describe-target-health", "TargetHealthDescriptions",
                                "--target-group-arn", group["TargetGroupArn"]):
                target, status = health["Target"], health["TargetHealth"]
                tid = target["Id"]
                display("     ", tid if group["TargetType"] == "instance" else group["TargetType"],
                        zones.get(tid, target.get("AvailabilityZone")), status["State"], "port", target.get("Port"),
                        status.get("Reason", ""))

    display("RDS instances, automated restore windows and manual snapshots")
    for db in fetch("rds", "describe-db-instances", "DBInstances"):
        subnets = db.get("DBSubnetGroup", {}).get("Subnets", [])
        azs = sorted({s["SubnetAvailabilityZone"]["Name"] for s in subnets})
        display(" ", db["DBInstanceIdentifier"], db["DBInstanceStatus"], db["Engine"],
                db.get("AvailabilityZone"), "Multi-AZ:", db.get("MultiAZ"),
                "secondary:", db.get("SecondaryAvailabilityZone"), "subnet AZs:", *azs,
                "retention (days):", db.get("BackupRetentionPeriod"),
                "latest:", db.get("LatestRestorableTime"))
    for backup in fetch("rds", "describe-db-instance-automated-backups", "DBInstanceAutomatedBackups"):
        window = backup.get("RestoreWindow", {})
        display("  PITR", backup.get("DBInstanceIdentifier"), backup.get("Status"),
                window.get("EarliestTime"), "to", window.get("LatestTime"))
    for snap in fetch("rds", "describe-db-snapshots", "DBSnapshots", "--snapshot-type", "manual"):
        display("  Snapshot", snap.get("DBInstanceIdentifier"), snap["DBSnapshotIdentifier"],
                snap.get("Status"), snap.get("SnapshotCreateTime"))

    display("AWS Backup | five newest EC2, EBS or RDS points per vault in the last 14 days")
    since = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat(timespec="seconds")
    for vault in fetch("backup", "list-backup-vaults", "BackupVaultList"):
        name = vault["BackupVaultName"]
        display(" ", name, "all recovery points:", vault.get("NumberOfRecoveryPoints"))
        points = fetch("backup", "list-recovery-points-by-backup-vault", "RecoveryPoints",
                       "--backup-vault-name", name, "--by-created-after", since)
        relevant = [p for p in points if p.get("ResourceType") in ("EC2", "EBS", "RDS")]
        if points and not relevant:
            display("   EMPTY matching resource types")
        for point in sorted(relevant, key=lambda p: p.get("CreationDate", ""), reverse=True)[:5]:
            display("   ", point["ResourceType"], point.get("ResourceName"),
                    point.get("Status"), point.get("CreationDate"))
    if fetch("iam", "get-role", "Role", "--role-name", "LabRole"):
        display("LabRole visible. Trust and effective permissions have not been tested.")
    display("Inventory cannot verify recovered rows, end-to-end failover, RTO or RPO.")
    return 2 if incomplete else 0


if __name__ == "__main__":
    sys.exit(main())
