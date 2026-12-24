"""Remove only the recorded resources from one disposable Member 4 run."""
import re
import time

from botocore.exceptions import BotoCoreError, ClientError

REGION = "us-east-1"
VAULT = "Primary-Backup-Vault"


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def tags(items):
    return {item["Key"]: item["Value"] for item in items}


def optional(call, missing, **arguments):
    try:
        return call(**arguments)
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in missing:
            raise
        return None


class Teardown:
    def __init__(self, project):
        p = self.p = project
        self.s = p.s
        self.run = p.run
        self.attempts = {}
        self.fingerprint = self.s.get("vault_created")
        check(re.fullmatch(r"m4-[a-f0-9]{8}", p.run) and p.run == self.s.get("run"), "Wrong run")
        who = p.sts.get_caller_identity()
        check(who["Account"] == p.account == self.s["account"] and
              re.search(r":assumed-role/(voclabs|LabRole)/", who["Arn"], re.I), "Wrong lab")
        for name in ("ec2", "ssm", "rds", "s3", "cloudformation", "backup", "elbv2"):
            check(getattr(p, name).meta.region_name == REGION, "Wrong region")

    def stack(self, label):
        sid = self.s[label]
        name = self.run + "-" + label
        prefix = f"arn:aws:cloudformation:{REGION}:{self.p.account}:stack/{name}/"
        check(sid.startswith(prefix), "Unexpected stack ARN")
        result = self.p.cloudformation.describe_stacks(StackName=sid)["Stacks"][0]
        check(result["StackId"] == sid and result["StackName"] == name and
              tags(result.get("Tags", [])).get("Drill") == self.run, "Stack ownership mismatch")
        return result

    def remove_stack(self, label):
        if label not in self.s:
            return True
        stack = self.stack(label)
        status = stack["StackStatus"]
        if status == "DELETE_COMPLETE":
            return True
        if status.endswith("_IN_PROGRESS"):
            return False
        check(status in {"CREATE_COMPLETE", "CREATE_FAILED", "ROLLBACK_COMPLETE",
                         "ROLLBACK_FAILED", "DELETE_FAILED"}, "Review unexpected stack state")
        if label == "storage":
            self.empty_storage()
        if label == "base":
            self.database("source")
        check(self.attempts.get(label, 0) < 3, "Check failed stack events and rerun cleanup")
        self.p.cloudformation.delete_stack(StackName=stack["StackId"])
        self.attempts[label] = self.attempts.get(label, 0) + 1
        self.p.emit("cleanup_stack_requested", name=label)
        return False

    def instance(self, label):
        if label not in self.s:
            return True
        e = self.p.ec2
        ident = self.s[label]
        res = optional(e.describe_instances, {"InvalidInstanceID.NotFound"}, InstanceIds=[ident])
        if not res:
            return True
        group = res["Reservations"][0]
        inst = group["Instances"][0]
        check(group["OwnerId"] == self.p.account and inst["InstanceId"] == ident, "Wrong instance")
        state = inst["State"]["Name"]
        if state == "terminated":
            return True
        if state == "shutting-down":
            return False
        name = self.run + "-" + label
        t = tags(inst.get("Tags", []))
        check(t.get("Drill") == self.run and t.get("Name") == name and
              inst["ClientToken"] == name and inst["VpcId"] == self.s["vpc"], "Unverified web host")
        maps = inst["BlockDeviceMappings"]
        if not maps and state == "pending":
            return False
        check(len(maps) == 1 and maps[0]["Ebs"]["DeleteOnTermination"], "Unexpected disk layout")
        disk = e.describe_volumes(VolumeIds=[maps[0]["Ebs"]["VolumeId"]])["Volumes"][0]
        check(tags(disk.get("Tags", [])).get("Drill") == self.run, "Unverified root disk")
        e.terminate_instances(InstanceIds=[ident])
        self.p.emit("cleanup_termination_requested", name=label)
        return False

    def database(self, suffix):
        name = self.run + "-" + suffix
        db = optional(self.p.db, {"DBInstanceNotFound", "DBInstanceNotFoundFault"}, name=name)
        if db:
            arn = f"arn:aws:rds:{REGION}:{self.p.account}:db:{name}"
            check(db["DBInstanceArn"] == arn and db["DBInstanceIdentifier"] == name, "Wrong database")
            labels = db.get("TagList") or self.p.rds.list_tags_for_resource(ResourceName=arn)["TagList"]
            check(tags(labels).get("Drill") == self.run, "Unverified database")
        return db

    def restore(self):
        if "restore" not in self.s:
            return True
        check(self.s["restore"] == self.run + "-recovery", "Wrong restore identifier")
        db = self.database("recovery")
        if not db:
            return True
        if db["DBInstanceStatus"] in {"creating", "deleting", "backing-up", "modifying"}:
            return False
        self.p.rds.delete_db_instance(DBInstanceIdentifier=self.s["restore"],
                                      SkipFinalSnapshot=True, DeleteAutomatedBackups=True)
        self.p.emit("cleanup_restore_requested")
        return False

    def secret(self):
        if not self.s.get("secret"):
            return True
        p = self.p
        check(p.key == f"/{self.run}/mysql", "Wrong parameter")
        params = p.ssm.describe_parameters(ParameterFilters=[
            dict(Key="Name", Option="Equals", Values=[p.key])])["Parameters"]
        if not params:
            return True
        t = p.ssm.list_tags_for_resource(ResourceType="Parameter", ResourceId=p.key)["TagList"]
        check(params[0]["Type"] == "SecureString" and tags(t).get("Drill") == self.run,
              "Unverified database parameter")
        p.ssm.delete_parameter(Name=p.key)
        return False

    def empty_storage(self):
        p = self.p
        batches = []
        for suffix in ("primary", "replica"):
            bucket = dict(Bucket=f"{self.run}-{p.account}-{suffix}", ExpectedBucketOwner=p.account)
            tagset = optional(p.s3.get_bucket_tagging, {"NoSuchBucket"}, **bucket)
            if tagset is None:
                continue
            check(tags(tagset["TagSet"]).get("Drill") == self.run, "Unverified S3 bucket")
            result = p.s3.list_object_versions(**bucket)
            items = result.get("Versions", []) + result.get("DeleteMarkers", [])
            check(not result["IsTruncated"] and all(t["Key"] == "proof.txt" for t in items),
                  "Unexpected S3 contents. Preserve both buckets for review")
            proof = (self.run + " CSC492 same-region replication check").encode()
            for version in result.get("Versions", []):
                check(version["Size"] == len(proof), "Unexpected size for the S3 proof")
                obj = p.s3.get_object(**bucket, Key="proof.txt", VersionId=version["VersionId"])
                try:
                    check(obj["Body"].read() == proof, "Unexpected S3 proof data")
                finally:
                    obj["Body"].close()
            if items:
                batches.append((bucket, [dict(Key=i["Key"], VersionId=i["VersionId"]) for i in items]))
        for bucket, objects in batches:
            r = p.s3.delete_objects(**bucket, Delete=dict(Objects=objects))
            check(not r.get("Errors"), "Some test versions remain")

    def vault_present(self):
        # A deleted vault can return AccessDenied on Describe. Require a successful
        # regional listing instead of treating any permission error as absence.
        token = {}
        while True:
            result = self.p.backup.list_backup_vaults(**token)
            if any(v["BackupVaultName"] == VAULT for v in result["BackupVaultList"]):
                return True
            if not result.get("NextToken"):
                return False
            token = dict(NextToken=result["NextToken"])

    def backup_plan(self):
        if "backupplan" not in self.s:
            check(not self.s.get("jobs"), "Missing backup stack record")
            return True
        p = self.p
        b = p.backup
        stack = self.stack("backupplan")
        if stack["StackStatus"] in {"CREATE_IN_PROGRESS", "ROLLBACK_IN_PROGRESS"}:
            return False
        if not self.vault_present():
            return self.remove_stack("backupplan")
        vault = optional(b.describe_backup_vault, {"ResourceNotFoundException"}, BackupVaultName=VAULT)
        if vault is None:
            return self.remove_stack("backupplan")
        arn = f"arn:aws:backup:{REGION}:{p.account}:backup-vault:{VAULT}"
        check(vault["BackupVaultArn"] == arn and not vault.get("Locked"), "Vault mismatch or lock")
        created = vault["CreationDate"].isoformat()
        if not self.fingerprint:
            # The team's template retains the vault. Establish its origin before removing the plan.
            r = p.cloudformation.describe_stack_resource(StackName=stack["StackId"],
                LogicalResourceId="PrimaryVault")["StackResourceDetail"]
            check(r["PhysicalResourceId"] in (arn, VAULT) and
                  r["ResourceType"] == "AWS::Backup::BackupVault" and
                  stack["CreationTime"] <= vault["CreationDate"] <= r["LastUpdatedTimestamp"],
                  "Vault creation does not match this stack")
            vt = b.list_tags(ResourceArn=arn).get("Tags", {})
            check(vt.get("Drill", self.run) == self.run and
                  vt.get("aws:cloudformation:stack-id", stack["StackId"]) == stack["StackId"],
                  "Vault tagged for a different stack")
            self.fingerprint = created
            p.save(vault_created=created)
        check(self.fingerprint == created, "Vault was replaced")
        removed = self.remove_stack("backupplan")
        expected = {}
        for kind, job in self.s.get("jobs", {}).items():
            check(kind in ("EC2", "RDS"), "Unexpected job type")
            src = (f"arn:aws:ec2:{REGION}:{p.account}:instance/{self.s['primary']}" if kind == "EC2"
                   else f"arn:aws:rds:{REGION}:{p.account}:db:{self.run}-source")
            data = b.describe_backup_job(BackupJobId=job)
            check(data["BackupJobId"] == job and data["BackupVaultName"] == VAULT and
                  data["ResourceArn"] == src and data["ResourceType"] == kind, "Wrong backup job")
            if data["State"] in {"CREATED", "PENDING", "RUNNING", "ABORTING"}:
                if data["State"] in {"CREATED", "PENDING"}:
                    b.stop_backup_job(BackupJobId=job)
                return False
            if data.get("RecoveryPointArn"):
                expected[data["RecoveryPointArn"]] = src
        listed = b.list_recovery_points_by_backup_vault(BackupVaultName=VAULT)
        points = listed["RecoveryPoints"]
        check(not listed.get("NextToken") and all(x["RecoveryPointArn"] in expected and
              expected[x["RecoveryPointArn"]] == x["ResourceArn"] for x in points),
              "Unexpected recovery point. Preserve the vault for review")
        for point in points:
            if point["Status"] != "DELETING":
                b.delete_recovery_point(BackupVaultName=VAULT, RecoveryPointArn=point["RecoveryPointArn"])
        if removed and not points and vault["NumberOfRecoveryPoints"] == 0:
            b.delete_backup_vault(BackupVaultName=VAULT)
            p.emit("cleanup_empty_vault_requested")
        return False

    def verify(self):
        p = self.p
        for label in ("base", "storage", "alb", "backupplan"):
            if label in self.s and self.stack(label)["StackStatus"] != "DELETE_COMPLETE":
                return False
        if self.database("source") or self.database("recovery"):
            return False
        # RDS may list automated snapshots for a few minutes after the DB disappears.
        owned = {self.run+"-source", self.run+"-recovery"}
        pages = p.rds.get_paginator("describe_db_snapshots")
        if any(x["DBInstanceIdentifier"] in owned for page in pages.paginate() for x in page["DBSnapshots"]):
            return False
        if "backupplan" in self.s and self.vault_present():
            return False
        filters = [dict(Name="tag:Drill", Values=[self.run])]
        if p.ec2.describe_volumes(Filters=filters)["Volumes"]:
            return False
        if p.ec2.describe_snapshots(OwnerIds=["self"], Filters=filters)["Snapshots"]:
            return False
        if p.ec2.describe_instances(Filters=filters + [dict(Name="instance-state-name",
            Values=["pending", "running", "stopping", "stopped", "shutting-down"])])["Reservations"]:
            return False
        for suffix in ("primary", "replica"):
            if "storage" in self.s and optional(p.s3.head_bucket, {"404", "NoSuchBucket", "NotFound"},
                Bucket=f"{self.run}-{p.account}-{suffix}", ExpectedBucketOwner=p.account) is not None:
                return False
        return True


def cleanup(project, timeout=1500):
    """Poll independent tasks together. Continue safe work if a resource needs manual review."""
    p = project
    end = time.monotonic() + min(1500, timeout)
    t = Teardown(p)
    tasks = dict(alb=lambda: t.remove_stack("alb"), primary=lambda: t.instance("primary"),
                 standby=lambda: t.instance("standby"), restore=t.restore, backupplan=t.backup_plan,
                 storage=lambda: t.remove_stack("storage"), secret=t.secret,
                 base=lambda: t.remove_stack("base"), verify=t.verify)
    done, blocked = set(), set()
    deps = {"base": {"alb", "primary", "standby", "restore"}, "verify": set(tasks) - {"verify"}}
    p.emit("cleanup_started")
    while time.monotonic() < end:
        pending = False
        for name, action in tasks.items():
            if name in done | blocked or not deps.get(name, set()) <= done:
                continue
            pending = True
            if time.monotonic() >= end:
                break
            try:
                if action():
                    done.add(name)
                    p.emit("cleanup_clear", component=name)
            except ClientError as exc:
                code = exc.response["Error"]["Code"]
                if code not in {"InvalidDBInstanceState", "InvalidDBInstanceStateFault", "Throttling",
                                "InvalidResourceStateException", "ConflictException", "ResourceInUseException",
                                "IncorrectInstanceState", "DependencyViolation", "RequestLimitExceeded"}:
                    blocked.add(name)
                p.emit("cleanup_issue", component=name, reason=code)
            except BotoCoreError as exc:
                # SDK transport failures can occur after a request was accepted. Re-read on retry.
                p.emit("cleanup_issue", component=name, reason=type(exc).__name__)
            except (KeyError, IndexError, TypeError) as exc:
                blocked.add(name)
                p.emit("cleanup_issue", component=name, reason="Review state and API response shape")
            except RuntimeError as exc:
                blocked.add(name)
                p.emit("cleanup_issue", component=name, reason=str(exc))
        if "verify" in done:
            p.save(cleaned=True)
            p.emit("cleanup_verified", recorded_components_clear=True)
            return
        if not pending:
            break
        time.sleep(min(15, max(0, end - time.monotonic())))
    p.emit("cleanup_incomplete", remaining=sorted(set(tasks) - done))
    raise RuntimeError("Review cleanup issues and rerun cleanup with the same state file")
