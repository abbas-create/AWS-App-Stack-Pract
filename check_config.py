"""Offline checks for the CSC492 backup template. No AWS credentials required."""
import json
import unittest
from pathlib import Path
import yaml

template = yaml.safe_load(Path(__file__).with_name("Member2-Backup.yaml").read_text())
resources = template["Resources"]


class BackupConfig(unittest.TestCase):
    def test_scope(self):
        self.assertCountEqual([v["Type"] for v in resources.values()], [
            "AWS::Backup::BackupVault", "AWS::Backup::BackupPlan",
            "AWS::Backup::BackupSelection"])
        self.assertEqual(template["Rules"]["RegionCheck"]["Assertions"][0]["Assert"]["Fn::Equals"],
                         [{"Ref": "AWS::Region"}, "us-east-1"])

    def test_schedule_and_vault(self):
        vault = resources["PrimaryVault"]
        self.assertEqual(vault["Properties"]["BackupVaultName"], "Primary-Backup-Vault")
        self.assertEqual(vault["DeletionPolicy"], "Retain")
        plan = resources["PrimaryPlan"]["Properties"]["BackupPlan"]
        self.assertEqual(plan["BackupPlanName"], "Primary-Backup-Plan")
        self.assertEqual(plan["BackupPlanRule"], [{
            "RuleName": "Daily-Backup-Rule",
            "TargetBackupVault": {"Ref": "PrimaryVault"},
            "ScheduleExpression": "cron(30 0 ? * * *)",
            "ScheduleExpressionTimezone": "Asia/Riyadh",
            "StartWindowMinutes": 480, "CompletionWindowMinutes": 10080,
            "Lifecycle": {"DeleteAfterDays": 7}, "EnableContinuousBackup": False}])

    def test_export_matches_template(self):
        export = json.loads(Path(__file__).with_name("backup-plan.json").read_text())
        rule, = resources["PrimaryPlan"]["Properties"]["BackupPlan"]["BackupPlanRule"]
        self.assertEqual(export["templateRules"], [{
            "ruleName": rule["RuleName"],
            "scheduleExpression": rule["ScheduleExpression"],
            "scheduleExpressionTimezone": rule["ScheduleExpressionTimezone"],
            "startWindowMinutes": rule["StartWindowMinutes"],
            "completionWindowMinutes": rule["CompletionWindowMinutes"],
            "lifecycle": {"toDeletedAfterDays": rule["Lifecycle"]["DeleteAfterDays"]},
        }])

    def test_role_and_tags(self):
        props = resources["PrimarySelection"]["Properties"]
        self.assertEqual(props["BackupPlanId"], {"Ref": "PrimaryPlan"})
        selection = props["BackupSelection"]
        self.assertEqual(selection["SelectionName"], "Primary-Backup-Resources")
        self.assertEqual(selection["IamRoleArn"]["Fn::Sub"],
                         "arn:${AWS::Partition}:iam::${AWS::AccountId}:role/LabRole")
        self.assertEqual(selection["Conditions"], {"StringEquals": [
            {"ConditionKey": "aws:ResourceTag/Backup", "ConditionValue": "Enabled"}]})
        self.assertCountEqual([r["Fn::Sub"] for r in selection["Resources"]], [
            "arn:${AWS::Partition}:ec2:${AWS::Region}:${AWS::AccountId}:instance/*",
            "arn:${AWS::Partition}:rds:${AWS::Region}:${AWS::AccountId}:db:*"])


if __name__ == "__main__":
    unittest.main()
