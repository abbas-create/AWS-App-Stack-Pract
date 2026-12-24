"""Offline only. HTTP, clock, terminal input, file creation and AWS CLI are simulated."""

import io
import json
import subprocess
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, mock_open, patch
from urllib.parse import urlsplit

import probe

PRIMARY, DR = "i-abcdef12", "i-abcdef34"
TG = "arn:aws:elasticloadbalancing:us-east-1:111222333444:targetgroup/web/0123456789abcdef"
MARKER = "M4-20261224T120000Z"
URL = "http://example.invalid/index.php"
PAGE = f"""<h1>CSC492 Student Management System</h1>
<p>Primary Availability Zone: us-east-1a</p>
<p style="color:green;">Database connected successfully</p>
<table><tr><th>ID</th><th>Name</th><th>Major</th><th>Date Created</th></tr>
<tr><td>5</td><td>{MARKER}</td><td>CS</td><td>2026-12-24</td></tr></table>"""


def response(az, body=PAGE, status=200):
    result = Mock(status=status)
    result.getheader.return_value = az
    result.read.return_value = body.encode()
    return result


def targets(a="healthy", b="healthy", port=80):
    return {"TargetHealthDescriptions": [
        {"Target": {"Id": i, "Port": port}, "TargetHealth": {"State": state}}
        for i, state in ((PRIMARY, a), (DR, b))
    ]}


def route():
    return [
        {"TargetGroups": [{"LoadBalancerArns": ["alb"], "TargetType": "instance",
                           "HealthCheckPath": "/index.php"}]},
        {"LoadBalancers": [{"Type": "application", "DNSName": "example.invalid",
                            "AvailabilityZones": [{"ZoneName": az} for az in (probe.A, probe.B)]}]},
        {"Listeners": [{"ListenerArn": "listener", "Port": 80, "Protocol": "HTTP"}]},
        {"Rules": [{"IsDefault": True, "Actions": [{"Type": "forward", "TargetGroupArn": TG}]}]}
    ]


class ProbeTests(unittest.TestCase):
    def simulate(self, checks, responses, *extra):
        argv = ["probe.py", URL, "--primary-id", PRIMARY, "--dr-id", DR,
                "--target-group", TG, "--marker", MARKER, "--timeout", str(2 * (len(checks) - 1) or 1),
                "--before-utc", "2026-12-24T11:59:59Z", "--ack-utc", "2026-12-24T12:00:01Z", *extra]
        zones = {"Reservations": [{"Instances": [
            {"InstanceId": i, "Placement": {"AvailabilityZone": az}}
            for i, az in ((PRIMARY, probe.A), (DR, probe.B))]}]}
        elapsed = 0

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        def fake_now():
            return probe.utc("2026-12-24T12:00:10Z") + timedelta(seconds=elapsed)

        with patch("sys.argv", argv), patch("probe.aws", side_effect=[zones, *route(), *checks]), \
                patch("probe.http.client.HTTPConnection") as http, patch("builtins.input"), \
                patch("probe.time.monotonic", lambda: elapsed), patch("probe.now", fake_now), \
                patch("probe.time.sleep", sleep), patch("builtins.open", mock_open()) as output, \
                patch("sys.stdout", new_callable=io.StringIO):
            http.return_value.getresponse.side_effect = responses
            code = probe.main()
            text = "".join(call.args[0] for call in output().write.call_args_list)
            for private in (MARKER, PRIMARY, DR, "111222333444", "example.invalid"):
                self.assertNotIn(private, text)
            return code, json.loads(text)

    def test_dr_streak_requires_exclusion_and_restarts_after_failure(self):
        excluded = targets("unhealthy")
        checks = [targets(), targets(), excluded, excluded, excluded, excluded, excluded]
        code, report = self.simulate(checks, [
            response(probe.A), response(probe.B), response(probe.B),
            response(probe.B, status=503), *[response(probe.B) for _ in range(3)]])
        self.assertEqual(code, 0)
        self.assertEqual(report["first_exclusion_s"], 2)
        self.assertEqual(report["first_of_three_dr_s"], 6)
        self.assertEqual(report["rto_confirmed_dr_s"], 10)
        self.assertEqual(report["failed_samples"], 1)
        self.assertEqual(report["ack_age_s"], 9)
        self.assertEqual(report["marker_age_upper_bound_s"], 11)

    def test_fail_open_unverified_az_changed_row_and_wrong_target(self):
        bad = targets("unhealthy")
        bad["TargetHealthDescriptions"].pop()
        checks = [targets(), targets("unhealthy", "unhealthy"), targets("unhealthy"),
                  targets("unhealthy"), bad, subprocess.TimeoutExpired("aws", 6)]
        code, report = self.simulate(checks, [
            response(probe.A), response(probe.B), response(None),
            response(probe.B, PAGE.replace("CS</td>", "IT</td>")), response(probe.B), response(probe.B)])
        self.assertEqual(code, 1)
        self.assertEqual(report["result"], "timeout")
        self.assertEqual(report["failed_samples"], 2)
        self.assertNotIn("rto_confirmed_dr_s", report)

    def test_missing_marker_bad_headers_redirect_and_wrong_port(self):
        for page in (PAGE.replace(MARKER, MARKER + "x"), PAGE.replace("Major", "Other"),
                     PAGE.replace("connected successfully", "failed"), PAGE.replace("System", "X")):
            self.assertEqual(self.simulate([targets()], [response(probe.A, page)])[1]["result"],
                             "baseline-failed")
        self.assertEqual(self.simulate([targets()], [response(probe.A, status=302)])[0], 1)
        self.assertEqual(self.simulate([targets(port=8080)], [response(probe.A)])[0], 1)

    def test_unhealthy_dr_blocks_fault_prompt(self):
        initial = targets(b="unhealthy")
        self.assertEqual(self.simulate([initial], [response(probe.A)])[0], 1)

    def test_wrong_dns_and_weighted_groups_are_rejected(self):
        args = SimpleNamespace(url=urlsplit(URL), target_group=TG)
        wrong_dns, split, extra_rule = route(), route(), route()
        wrong_dns[1]["LoadBalancers"][0]["DNSName"] = "another.invalid"
        split[-1]["Rules"][0]["Actions"][0]["ForwardConfig"] = {
            "TargetGroups": [{"TargetGroupArn": TG}, {"TargetGroupArn": "another"}]}
        extra_rule[-1]["Rules"].append({"IsDefault": False})
        for data in (wrong_dns, split, extra_rule):
            with patch("probe.aws", side_effect=data):
                self.assertFalse(probe.route_matches(args))

    def test_service_can_recover_without_all_rows(self):
        extra = "<tr><td>7</td><td>Test</td><td>CS</td><td>2026-12-23</td></tr>"
        before = PAGE.replace("</table>", extra + "</table>")
        for body in (PAGE, PAGE.replace(MARKER, "older")):
            code, report = self.simulate([targets()] + [targets("unhealthy")] * 3,
                                         [response(probe.A, before)] + [response(probe.B, body)] * 3)
            self.assertEqual(code, 1)
            self.assertEqual(report["result"], "data-not-confirmed")
            self.assertEqual(report["web_confirmed_s"], 4)
            self.assertNotIn("rto_confirmed_dr_s", report)
            self.assertEqual(report["recovery_point_evidence"], "unmeasured")

    def test_unused_is_not_an_automatic_health_failure(self):
        code, report = self.simulate([targets()] + [targets("unused")] * 3,
                                     [response(probe.A)] + [response(probe.B)] * 3)
        self.assertEqual(code, 1)
        self.assertNotIn("first_exclusion_s", report)

    def test_partial_table_and_duplicate_marker_fail_the_baseline(self):
        for body in (PAGE[:-8], PAGE + PAGE):
            self.assertEqual(self.simulate([targets()], [response(probe.A, body)])[0], 1)


if __name__ == "__main__":
    unittest.main()
