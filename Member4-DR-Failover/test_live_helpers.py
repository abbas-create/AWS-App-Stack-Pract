"""No credentials, network, host changes or actual fault injection."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import app_setup
import drill
try:
    import lab
except ModuleNotFoundError as exc:
    if exc.name != "boto3":
        raise
    lab = None


class IsolationTests(unittest.TestCase):
    def test_unknown_php_is_rejected(self):
        with self.assertRaises(ValueError):
            app_setup._page("<?php // different program")

    def test_repair_is_limited_to_known_query(self):
        start = "r, created_at FROM students ORDER BY id');\n} catch (mysqli_sql_exception $e) {"
        page = start + """<?php
$conn = new mysqli($config['host'], $config['user'], $config['password'], $config['database']);
$result = $conn->query('SELECT id, name, majo
} ?>"""
        fixed = app_setup._page(page)
        self.assertTrue(fixed.startswith("<?php"))
        self.assertIn("name, major, created_at FROM students ORDER BY id", fixed)
        self.assertIn("MYSQLI_OPT_SSL_VERIFY_SERVER_CERT", fixed)

    def test_command_cannot_target_other_region(self):
        ssm = SimpleNamespace(meta=SimpleNamespace(region_name="us-west-2"))
        with self.assertRaises(ValueError):
            app_setup.send(ssm, "i-12345678", "true")

    def test_no_target_health_for_unregistered_host(self):
        elb = Mock()
        elb.describe_target_health.return_value = {"TargetHealthDescriptions": []}
        with self.assertRaises(RuntimeError):
            drill._health(elb, "test", "i-12345678", "i-23456789")


@unittest.skipIf(lab is None, "Install boto3 for the optional controller tests")
class ControllerTests(unittest.TestCase):
    def subject(self):
        p = lab.Lab.__new__(lab.Lab)
        p.run = "m4-01234567"
        p.s = {"marker": {"ack_utc": "2026-01-01T00:00:05Z"}}
        p.outputs = Mock(return_value={"SourceDB": "source", "Group":"subnets", "DbSG": "sg-test"})
        p.db = Mock(return_value=dict(DBInstanceStatus="available", DBInstanceIdentifier="source",
                    BackupRetentionPeriod=1, AvailabilityZone="us-east-1a",
                    DBParameterGroups=[dict(DBParameterGroupName="mysql")],
                    LatestRestorableTime=datetime(2026,1,1,0,0,4,tzinfo=timezone.utc)))
        p.save, p.emit, p.rds = Mock(), Mock(), Mock()
        return p

    def test_pitr_must_cover_marker(self):
        p = self.subject()
        with self.assertRaises(RuntimeError):
            p.restore()
        p.rds.restore_db_instance_to_point_in_time.assert_not_called()

    def test_private_point_in_other_zone(self):
        p = self.subject()
        point = datetime(2026,1,1,0,0,6,tzinfo=timezone.utc)
        p.db.return_value["LatestRestorableTime"] = point
        p.restore()
        args = p.rds.restore_db_instance_to_point_in_time.call_args.kwargs
        self.assertEqual(args["RestoreTime"], point)
        self.assertEqual(args["AvailabilityZone"], "us-east-1b")
        self.assertFalse(args["PubliclyAccessible"])
        self.assertNotEqual(args["SourceDBInstanceIdentifier"], args["TargetDBInstanceIdentifier"])

    def test_subnets_do_not_overlap_existing_ranges(self):
        ranges = lab.free_ranges({"CidrBlock":"10.0.0.0/24"},[{"CidrBlock":"10.0.0.128/25"}])
        self.assertEqual(ranges, ["10.0.0.0/26","10.0.0.64/26"])

    def test_changed_restore_blocks_drill(self):
        p = self.subject()
        p.s["marker"].update(marker="marker", digest="a"*64, row_count=6)
        p.configure = Mock(return_value=dict(marker="marker",digest="b"*64,row_count=6))
        with self.assertRaises(RuntimeError):
            p.compare()
        p.save.assert_not_called()
