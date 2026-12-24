"""Run a disposable CSC492 drill in an empty Learner Lab. One explicit phase at a time."""
import argparse
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import secrets
import string
from datetime import datetime, timezone
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

HERE = Path(__file__).resolve().parent
REGION = "us-east-1"
AZ = ["us-east-1a", "us-east-1b"]
VAULT = "Primary-Backup-Vault"
FILES = {
    "Member1-Primary-Stack/user-data.sh": "f8b9dc490aa2e054e9cf64e2be4f587442b8abf50f7563cc4e7b504a214f6d38",
    "Member1-Primary-Stack/database.sql": "758d308e9b73491a470855b0f5779ee897b97e7c1d6da1f8d53b65b4781d1d17",
    "Member1-Primary-Stack/index.php": "e85c7acac900e9e28955d90e5a8c55924ad6ff3472fdd69eac11b7d1fa00e9c8",
    "Member2-Backup.yaml": "c5d19ae419588227f36c9e359a2761e76aa8c0dfd90fa1e788caf2646bf37c31",
    "Member3-Storage-DB-Resilience/member-3/s3-replication.yaml": "a213bd32077853f782a1ffc1c7029720e1826f4847fc951c8b40be424bc2c19f"
}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def now():
    return datetime.now(timezone.utc)


def iso(t):
    return t.astimezone(timezone.utc).isoformat()


def stamp(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def code(ex):
    return ex.response["Error"]["Code"]


def free_ranges(vpc, subnets):
    used = [ipaddress.ip_network(x["CidrBlock"]) for x in subnets]
    net = ipaddress.ip_network(vpc["CidrBlock"])
    require(net.prefixlen <= 24, "Need space for two private subnets")
    free = [str(n) for n in net.subnets(new_prefix=26) if not any(n.overlaps(x) for x in used)]
    require(len(free) >= 2, "No space for two fresh private /26s")
    return free[-2:]


class Lab:
    def __init__(self, run, team, statefile, expected, store=None):
        require(re.fullmatch("m4-[0-9a-f]{8}", run), "Use m4- and eight random lowercase hex digits")
        self.run, self.team, self.file, self.store = run, Path(team), Path(statefile), store
        self.key = f"/{run}/mysql"
        self.session = boto3.Session(region_name=REGION)
        for n in ("sts", "ec2", "ssm", "iam", "cloudformation", "backup", "s3", "elbv2", "rds"):
            setattr(self, n, self.session.client(n, config=Config(
                connect_timeout=6, read_timeout=30, retries={"max_attempts": 3, "mode": "standard"})))
        who = self.sts.get_caller_identity()
        self.account = who["Account"]
        require(self.account == expected, "Account mismatch")
        require(re.search(r":assumed-role/(voclabs|LabRole)/", who["Arn"], re.I), "Use only the course lab session")
        if store:
            self.s = store.read()
        else:
            self.s = json.loads(self.file.read_text()) if self.file.exists() else {}
        if self.s:
            require(self.s["run"] == run and self.s["account"] == expected, "Wrong state file")

    def save(self, **items):
        self.s.update(items)
        if self.store:
            self.store.write(self.s)
        else:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.s, indent=2))
            tmp.replace(self.file)

    def emit(self, event, **fields):
        entry = dict(utc=iso(now()), event=event, **fields)
        print(json.dumps(entry, default=str), flush=True)
        if not self.store:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            with self.file.with_suffix(".jsonl").open("a") as out:
                out.write(json.dumps(entry, default=str) + "\n")

    def check_files(self):
        for rel, digest in FILES.items():
            content = (self.team / rel).read_bytes()
            require(digest in (hashlib.sha256(content).hexdigest(), hashlib.sha256(content.replace(b"\r\n",b"\n")).hexdigest()),
                    f"Review modified team source before deployment: {rel}")

    def preflight(self):
        self.check_files()
        e = self.ec2
        v = e.describe_vpcs(Filters=[dict(Name="isDefault", Values=["true"])])["Vpcs"]
        require(len(v) == 1, "Use a lab with a default VPC")
        vpc = v[0]["VpcId"]
        sub = e.describe_subnets(Filters=[dict(Name="vpc-id", Values=[vpc])])["Subnets"]
        ids = [next(x["SubnetId"] for x in sub if x["AvailabilityZone"] == z and
                    x["DefaultForAz"] and x["AvailableIpAddressCount"] >= 12) for z in AZ]
        ranges = free_ranges(v[0], sub)
        require(not e.describe_instances(Filters=[dict(Name="instance-state-name", Values=["pending","running","stopping","stopped"])])["Reservations"],
                "Use an empty lab. EC2 instances exist")
        require(not self.rds.describe_db_instances()["DBInstances"], "RDS instances already exist")
        require(not self.elbv2.describe_load_balancers()["LoadBalancers"], "Load balancers already exist")
        require(not any(x["BackupVaultName"] == VAULT for x in self.backup.list_backup_vaults()["BackupVaultList"]),
                "Member 2 vault exists. Preserve it")
        require(not any(x["BackupPlanName"] == "Primary-Backup-Plan" for x in self.backup.list_backup_plans()["BackupPlansList"]),
                "Member 2 plan exists. Preserve it")
        profile = self.iam.get_instance_profile(InstanceProfileName="LabInstanceProfile")["InstanceProfile"]
        require(any(r["RoleName"]=="LabRole" for r in profile["Roles"]), "Lab profile mismatch")
        trust = self.iam.get_role(RoleName="LabRole")["Role"]["AssumeRolePolicyDocument"]
        opt = self.backup.describe_region_settings()["ResourceTypeOptInPreference"]
        self.emit("preflight", region=REGION, empty_lab=True, az=AZ,
                  service_trust={k:k+".amazonaws.com" in str(trust) for k in ("backup","s3","ec2","cloudformation")},
                  opted_in={k:opt.get(k) for k in ["EC2","EBS","RDS"]})
        require(all(opt.get(k) for k in ("EC2","EBS","RDS")), "Review AWS Backup service opt-ins")
        require(all(k+".amazonaws.com" in str(trust) for k in ("backup","s3","ec2")), "Check LabRole service trust")
        image = self.ssm.get_parameter(Name="/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64")["Parameter"]["Value"]
        versions = self.rds.describe_db_engine_versions(Engine="mysql",EngineVersion="8.4",DefaultOnly=True)["DBEngineVersions"]
        require(versions, "No default MySQL 8.4 engine")
        mysql = versions[0]["EngineVersion"]
        opts = self.rds.describe_orderable_db_instance_options(Engine="mysql",EngineVersion=mysql,DBInstanceClass="db.t3.micro")["OrderableDBInstanceOptions"]
        require(any(x["StorageType"]=="gp3" and x["MinStorageSize"] <= 20 and set(AZ) <= {a["Name"] for a in x["AvailabilityZones"]} for x in opts),
                "MySQL 8.4 micro unavailable in one of the requested zones")
        self.emit("ready",mysql=mysql,ami="AL2023",subnets=len(ids))
        return dict(vpc=vpc,subnets=ids,ranges=ranges,image=image,mysql=mysql)

    def stack(self, label, path, **params):
        require(label not in self.s, "Stack already recorded")
        r = self.cloudformation.create_stack(StackName=self.run+"-"+label,TemplateBody=path.read_text(encoding="utf-8"),
            Parameters=[dict(ParameterKey=k,ParameterValue=v) for k,v in params.items()],
            Tags=[dict(Key="Drill",Value=self.run)], TimeoutInMinutes=45, OnFailure="ROLLBACK")
        self.save(**{label:r["StackId"]})
        self.emit("stack_requested",name=label)

    def state(self,label):
        stack = self.cloudformation.describe_stacks(StackName=self.s[label])["Stacks"][0]
        return stack["StackStatus"], {x["OutputKey"]:x["OutputValue"] for x in stack.get("Outputs",[])}

    def outputs(self,label):
        status, result = self.state(label)
        require(status=="CREATE_COMPLETE",label+" "+status)
        return result

    def start(self):
        require(not self.s, "Run already exists")
        conf = self.preflight()
        self.save(account=self.account, run=self.run, started=iso(now()),**conf)
        self.stack("storage", self.team/list(FILES)[-1],ProjectPrefix=self.run)
        self.stack("backupplan",self.team/"Member2-Backup.yaml")
        self.base()

    def base(self):
        s = self.s
        if not s.get("secret"):
            pw = "".join(secrets.choice(string.ascii_letters+string.digits) for _ in range(30))
            self.ssm.put_parameter(Name=self.key,Type="SecureString",Value=pw,Overwrite=False,
                                   Tags=[dict(Key="Drill",Value=self.run)])
            self.save(secret=True)
        pw = self.ssm.get_parameter(Name=self.key,WithDecryption=True)["Parameter"]["Value"]
        self.stack("base",HERE/"base.yaml",Vpc=s["vpc"],CidrA=s["ranges"][0],CidrB=s["ranges"][1],
                   RunName=self.run,Password=pw,MysqlVersion=s["mysql"])

    def db(self, name):
        return self.rds.describe_db_instances(DBInstanceIdentifier=name)["DBInstances"][0]

    def web(self, index):
        key = ["primary","standby"][index]
        if key in self.s:
            return self.s[key]
        out = self.outputs("base")
        txt = (self.team / "Member1-Primary-Stack/user-data.sh").read_text()
        if index == 1:
            txt = txt.replace("Primary Web Server","Recovery Web Server").replace(AZ[0], AZ[1])
        tags = [dict(Key="Name",Value=self.run+"-"+key),dict(Key="Drill",Value=self.run)]
        resp = self.ec2.run_instances(ImageId=self.s["image"],InstanceType="t3.micro",
            ClientToken=self.run+"-"+key,MinCount=1,MaxCount=1,
            CreditSpecification={"CpuCredits":"standard"},
            MetadataOptions=dict(HttpTokens="required",HttpEndpoint="enabled"),
            IamInstanceProfile=dict(Name="LabInstanceProfile"),
            NetworkInterfaces=[dict(AssociatePublicIpAddress=True,DeleteOnTermination=True,DeviceIndex=0,
                SubnetId=self.s["subnets"][index],Groups=[out[["WebA","WebB"][index]]])],
            BlockDeviceMappings=[dict(DeviceName="/dev/xvda",Ebs=dict(VolumeSize=8,VolumeType="gp3",Encrypted=True,DeleteOnTermination=True))],
            TagSpecifications=[dict(ResourceType="instance",Tags=tags+([dict(Key="Backup",Value="Enabled")] if not index else [])),
                               dict(ResourceType="volume",Tags=tags)],UserData=txt)
        instance = resp["Instances"][0]
        self.save(**{key:instance["InstanceId"]})
        require(instance["Placement"]["AvailabilityZone"]==AZ[index],"EC2 AZ mismatch")
        self.emit("web_launch",az=AZ[index])
        return instance["InstanceId"]

    def action(self,phase):
        if phase == "preflight":
            return self.preflight()
        if phase == "start":
            return self.start()
        require(self.s,"No run state")
        if phase == "cleanup":
            from cleanup import cleanup
            return cleanup(self)
        if phase == "status":
            return self.status()
        require((now()-stamp(self.s["started"])).total_seconds() < 5400,
                "Lab time guard reached. Clean up now")
        self.check_files()
        return dict(base=self.base,primary=lambda:self.web(0),seed=self.seed,backups=self.backups,points=self.points,
                    replicate=self.replicate,restore=self.restore,standby=lambda:self.web(1),
                    compare=self.compare,alb=self.alb,drill=self.drill)[phase]()

    def status(self):
        for label in ("storage","backupplan","base","alb"):
            if label in self.s:
                st,_=self.state(label)
                self.emit("stack",name=label,state=st)
        for label in ("primary","standby"):
            if label in self.s:
                self.emit("managed_host",name=label,online=self.online(self.s[label]))
        for label in (self.run+"-source",self.run+"-recovery"):
            try:
                db=self.db(label)
                point=db.get("LatestRestorableTime")
                self.emit("mysql",az=db["AvailabilityZone"],state=db["DBInstanceStatus"],
                          last_restore=iso(point) if point else None,private=not db["PubliclyAccessible"])
            except ClientError as exc:
                if code(exc)!="DBInstanceNotFound":raise
        for kind,job in self.s.get("jobs",{}).items():
            r=self.backup.describe_backup_job(BackupJobId=job)
            self.emit("backup_job",kind=kind,state=r["State"],category=r.get("MessageCategory"))
        if "alb" in self.s and self.state("alb")[0]=="CREATE_COMPLETE":
            tg=self.outputs("alb")["TargetGroupArn"]
            data=self.elbv2.describe_target_health(TargetGroupArn=tg)["TargetHealthDescriptions"]
            self.emit("health",**{k:next((x["TargetHealth"]["State"] for x in data if x["Target"]["Id"]==self.s[k]),"missing") for k in ("primary","standby")})

    def online(self, instance):
        result = self.ssm.describe_instance_information(Filters=[dict(Key="InstanceIds",Values=[instance])])
        return any(i["PingStatus"]=="Online" for i in result["InstanceInformationList"])

    def configure(self, primary):
        import app_setup
        index = int(not primary)
        instance = self.s[["primary","standby"][index]]
        dbname = self.outputs("base")["SourceDB"] if primary else self.s["restore"]
        info = self.db(dbname)
        require(info["DBInstanceStatus"]=="available" and info["AvailabilityZone"]==AZ[index]
                and not info["PubliclyAccessible"] and info["StorageEncrypted"], "Private RDS not ready")
        require(self.online(instance), "Wait for Systems Manager")
        host = self.ec2.describe_instances(InstanceIds=[instance])["Reservations"][0]["Instances"][0]
        require(dict((t["Key"],t["Value"]) for t in host["Tags"]).get("Drill")==self.run
                and host["Placement"]["AvailabilityZone"]==AZ[index],"Host ownership mismatch")
        command = "set -eu\ncloud-init status --wait >/dev/null || systemctl is-active --quiet httpd\n" \
                  "systemctl is-active --quiet php-fpm\nsystemctl is-active --quiet httpd\n"
        app_setup.wait(self.ssm,instance,app_setup.send(self.ssm,instance,command))
        return app_setup.setup(self.ssm,instance,info["Endpoint"]["Address"],self.key,primary,self.team)

    def seed(self):
        require("marker" not in self.s,"Already seeded")
        result = self.configure(True)
        self.save(marker=result)
        self.emit("source_read",az=AZ[0],rows=result["row_count"],marker_ack=result["ack_utc"])

    def backups(self):
        require(self.s.get("marker"),"Seed first")
        out = self.outputs("backupplan")
        require(out["VaultName"]==VAULT,"Unexpected vault")
        sources = dict(EC2="arn:aws:ec2:"+REGION+":"+self.account+":instance/"+self.s["primary"],
                       RDS=self.db(self.outputs("base")["SourceDB"])["DBInstanceArn"])
        jobs = self.s.get("jobs",{})
        for kind,arn in sources.items():
            if kind in jobs:continue
            result=self.backup.start_backup_job(BackupVaultName=VAULT,ResourceArn=arn,
                IamRoleArn="arn:aws:iam::"+self.account+":role/LabRole",IdempotencyToken=self.run+kind,
                Lifecycle=dict(DeleteAfterDays=7),StartWindowMinutes=60,
                RecoveryPointTags=dict(Drill=self.run))
            jobs[kind]=result["BackupJobId"]
            self.save(jobs=jobs)
            self.emit("on_demand_backup_requested",kind=kind,vault=VAULT)

    def points(self):
        out = self.outputs("backupplan")
        require(out["VaultName"] == VAULT, "Wrong backup vault")
        plan = self.backup.get_backup_plan(BackupPlanId=out["PlanId"])["BackupPlan"]
        rule, = plan["Rules"]
        self.emit("plan", vault=rule["TargetBackupVaultName"],schedule=rule["ScheduleExpression"],
                  timezone=rule.get("ScheduleExpressionTimezone"),retention_days=rule["Lifecycle"]["DeleteAfterDays"])
        listed = self.backup.list_recovery_points_by_backup_vault(BackupVaultName=VAULT)["RecoveryPoints"]
        for kind, job in self.s.get("jobs",{}).items():
            data = self.backup.describe_backup_job(BackupJobId=job)
            point = next((x for x in listed if x["RecoveryPointArn"] == data.get("RecoveryPointArn")
                          and x["ResourceArn"] == data["ResourceArn"]),None)
            self.emit("recovery_point", kind=kind, job=data["State"], status=point["Status"] if point else "absent")
            if kind=="EC2" and point and point["Status"]=="COMPLETED":
                ami = point["RecoveryPointArn"].split("/")[-1]
                require(re.fullmatch("ami-[0-9a-f]+",ami), "Review EC2 recovery point ARN")
                img, = self.ec2.describe_images(ImageIds=[ami], Owners=["self"])["Images"]
                ids = [d["Ebs"]["SnapshotId"] for d in img["BlockDeviceMappings"] if "Ebs" in d]
                require(len(ids)==1,"Unexpected backup disk count")
                snap, = self.ec2.describe_snapshots(SnapshotIds=ids,OwnerIds=["self"])["Snapshots"]
                self.emit("ebs_snapshot",state=snap["State"],size_gib=snap["VolumeSize"],encrypted=snap["Encrypted"])

    def replicate(self):
        out = self.outputs("storage")
        a,b = (out[k+"BucketName"] for k in ("Primary","Replica"))
        body = (self.run+" CSC492 same-region replication check").encode()
        for bucket in (a,b):
            require(bucket.startswith(self.run+"-") and self.s3.get_bucket_versioning(Bucket=bucket)["Status"]=="Enabled",
                    "Versioning required on both drill buckets")
        rule=self.s3.get_bucket_replication(Bucket=a)["ReplicationConfiguration"]["Rules"][0]
        require(rule["Status"]=="Enabled" and rule["Destination"]["Bucket"]=="arn:aws:s3:::"+b,"Replication config mismatch")
        if "proof" not in self.s:
            r=self.s3.put_object(Bucket=a,Key="proof.txt",Body=body,IfNoneMatch="*")
            self.save(proof=r["VersionId"])
        states=[]
        for bucket in (a,b):
            try:
                r = self.s3.get_object(Bucket=bucket,Key="proof.txt")
                require(r["Body"].read()==body,"Unexpected content")
                states.append(r.get("ReplicationStatus","UNREPORTED"))
            except ClientError as ex:
                if code(ex) not in ("NoSuchKey","404"):raise
                states.append("absent")
        ok=states[0] in ("COMPLETED","COMPLETE") and states[1]=="REPLICA"
        self.emit("s3_replication",source=states[0],destination=states[1],verified=ok)
        self.save(srr=states)

    def restore(self):
        require("restore" not in self.s,"Restore already initiated")
        out=self.outputs("base")
        db=self.db(out["SourceDB"])
        latest=db.get("LatestRestorableTime")
        require(latest and latest>=stamp(self.s["marker"]["ack_utc"]) and db["DBInstanceStatus"]=="available",
                "Wait until PITR covers the committed marker and the source is available")
        require(db["BackupRetentionPeriod"]==1 and db["AvailabilityZone"]==AZ[0],"Source mismatch")
        target=self.run+"-recovery"
        started=iso(now())
        # Pin Member 3's latest observed restore point for a reproducible age at fault.
        self.rds.restore_db_instance_to_point_in_time(
            SourceDBInstanceIdentifier=db["DBInstanceIdentifier"],TargetDBInstanceIdentifier=target,
            RestoreTime=latest, AvailabilityZone=AZ[1], DBInstanceClass="db.t3.micro",
            MultiAZ=False,PubliclyAccessible=False,DBSubnetGroupName=out["Group"],
            VpcSecurityGroupIds=[out["DbSG"]],DBParameterGroupName=db["DBParameterGroups"][0]["DBParameterGroupName"],
            StorageType="gp3",DeletionProtection=False,Tags=[dict(Key="Drill",Value=self.run)])
        self.save(restore=target,restore_started=started,point=iso(latest))
        self.emit("pitr_requested",az=AZ[1],point=iso(latest),request_utc=started)

    def compare(self):
        require(not self.s.get("matched"), "Already verified")
        result = self.configure(False)
        require(all(result[k]==self.s["marker"][k] for k in ("marker","digest","row_count")),"Restored rows differ")
        seconds = (now()-stamp(self.s["restore_started"])).total_seconds()
        self.save(matched=True,read_verified_s=seconds)
        self.emit("recovery_read",az=AZ[1],rows=result["row_count"],matched=True,request_to_verified_read_s=seconds)

    def alb(self):
        require(self.s.get("restore"),"Restore required")
        self.stack("alb",HERE/"alb.yaml",Vpc=self.s["vpc"],SubnetA=self.s["subnets"][0],SubnetB=self.s["subnets"][1],
                   LoadBalancerSecurityGroup=self.outputs("base")["AlbSG"],PrimaryInstance=self.s["primary"],
                   RecoveryInstance=self.s["standby"])

    def drill(self):
        import drill
        require(self.s.get("matched") and not self.s.get("results"),"Verify the restore first or check the previous result")
        out=self.outputs("alb")
        metrics=drill.drill(self.ssm,self.elbv2,self.s["primary"],self.s["standby"],urlsplit(out["ApplicationURL"]).hostname,
                            out["TargetGroupArn"],self.s["marker"],self.emit)
        age=(stamp(metrics["fault_utc"])-stamp(self.s["point"])).total_seconds()
        self.save(results=metrics,point_age_s=age)
        self.emit("measured",rto_confirmed_dr_s=metrics["rto_confirmed_dr_s"],restore_point_age_s=age,
                  missing_rows=metrics["observed_missing_rows"],read_verified_s=self.s["read_verified_s"])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase",choices="preflight start status primary seed backups points replicate restore standby compare alb drill cleanup".split())
    parser.add_argument("--account",required=True,help="Your authorized 12-digit lab account ID")
    parser.add_argument("--run",required=True,help="m4- plus eight unique lowercase hex digits")
    parser.add_argument("--team",type=Path,default=HERE.parent)
    args=parser.parse_args()
    require(re.fullmatch("m4-[a-f0-9]{8}",args.run),"Invalid name")
    state=HERE/"private"/(args.run+".json")
    Lab(args.run,args.team,state,args.account).action(args.phase)
