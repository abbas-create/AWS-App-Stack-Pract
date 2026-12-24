"""Offline checks only. No AWS session required."""

import io
import json
import subprocess
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import inspect_lab


class InventoryTests(unittest.TestCase):
    def run_scan(self, overrides):
        fixtures = {
            "describe-instances": {"Reservations": []},
            "describe-load-balancers": {"LoadBalancers": []},
            "describe-db-instances": {"DBInstances": []},
            "describe-db-instance-automated-backups": {"DBInstanceAutomatedBackups": []},
            "describe-db-snapshots": {"DBSnapshots": []},
            "list-backup-vaults": {"BackupVaultList": []},
            "get-role": {"Role": {"RoleName": "LabRole"}},
            **overrides,
        }

        def fake_cli(cmd, **kwargs):
            self.assertEqual(cmd[0], "aws")
            self.assertEqual(cmd[cmd.index("--region") + 1], "us-east-1")
            self.assertTrue(cmd[2].startswith(("describe-", "list-", "get-role")))
            response = fixtures[cmd[2]]
            if isinstance(response, Exception):
                raise response
            return subprocess.CompletedProcess(cmd, 0, json.dumps(response).encode())

        with patch("inspect_lab.subprocess.run", fake_cli), redirect_stdout(io.StringIO()) as out:
            code = inspect_lab.main()
        return code, out.getvalue()

    def test_empty_is_distinct_from_denied(self):
        code, text = self.run_scan({})
        self.assertEqual(code, 0)
        self.assertIn("EMPTY describe-db-instances", text)
        denial = b"An error occurred (AccessDeniedException) ... 111222333444"
        code, text = self.run_scan({"describe-db-instances": subprocess.CalledProcessError(
            254, "aws", stderr=denial)})
        self.assertEqual(code, 2)
        self.assertIn("UNKNOWN describe-db-instances - AccessDeniedException", text)
        self.assertNotIn("EMPTY describe-db-instances", text)
        self.assertNotIn("111222333444", text)
        self.assertIn("LabRole visible", text)

    def test_a_and_b_mapping_restore_window_and_redaction(self):
        instances = [{"InstanceId": "i-" + zone, "Placement": {"AvailabilityZone": "us-east-1" + zone},
                      "State": {"Name": "running"}} for zone in "ab"]
        health = [{"Target": {"Id": "i-" + z}, "TargetHealth": {"State": "healthy"}} for z in "ab"]
        code, text = self.run_scan({
            "describe-instances": {"Reservations": [{"Instances": instances}]},
            "describe-load-balancers": {"LoadBalancers": [{
                "LoadBalancerName": "test", "Type": "application", "State": {"Code": "active"},
                "AvailabilityZones": [{"ZoneName": "us-east-1a"}, {"ZoneName": "us-east-1b"}],
                "LoadBalancerArn": "private-arn"}]},
            "describe-target-groups": {"TargetGroups": [{"TargetGroupName": "web",
                "TargetType": "instance", "HealthCheckPath": "/index.php?private-query",
                "TargetGroupArn": "private-arn"}]},
            "describe-target-health": {"TargetHealthDescriptions": health},
            "describe-db-instance-automated-backups": {"DBInstanceAutomatedBackups": [{
                "DBInstanceIdentifier": "primary", "Status": "active",
                "RestoreWindow": {"EarliestTime": "earliest", "LatestTime": "latest"}}]},
            "list-backup-vaults": {"BackupVaultList": [{"BackupVaultName": "v-111222333444"}]},
            "list-recovery-points-by-backup-vault": {"RecoveryPoints": [
                {"ResourceType": "RDS", "Status": "COMPLETED", "CreationDate": "day1"}]},
        })
        self.assertEqual(code, 0)
        for expected in ("i-a us-east-1a healthy", "i-b us-east-1b healthy", "/index.php",
                         "earliest to latest", "COMPLETED day1", "v-[redacted]"):
            self.assertIn(expected, text)
        self.assertNotIn("private-", text)
        self.assertNotIn("111222333444", text)


if __name__ == "__main__":
    unittest.main()
