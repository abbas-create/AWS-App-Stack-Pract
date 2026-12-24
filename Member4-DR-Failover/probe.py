"""Measure a Member 1 PHP failover using fresh HTTP requests and ALB target health."""

import argparse
import http.client
import json
import re
import subprocess
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit

A, B = "us-east-1a", "us-east-1b"


def now():
    return datetime.now(timezone.utc)


def utc(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo != timezone.utc:
        raise ValueError("include Z or +00:00")
    return stamp


class Page(HTMLParser):
    """Read visible application fields without storing their values in the report."""
    def __init__(self):
        super().__init__()
        self.heading = self.connected = self.students = self.complete = False
        self.malformed = False
        self.rows, self.row, self.buf = [], [], []

    def handle_starttag(self, tag, attrs):
        if tag in ("h1", "p", "th", "td"):
            self.buf = []
        elif tag == "table":
            self.students = False
        elif tag == "tr":
            self.row = []

    def handle_data(self, data):
        self.buf.append(data)

    def handle_endtag(self, tag):
        value = "".join(self.buf).strip()
        if tag == "h1":
            self.heading |= value == "CSC492 Student Management System"
        elif tag == "p":
            self.connected |= value == "Database connected successfully"
        elif tag in ("th", "td"):
            self.row.append(value)
        elif tag == "tr":
            if self.row == ["ID", "Name", "Major", "Date Created"]:
                self.students = True
            elif self.students:
                if len(self.row) != 4 or not all(self.row) or not self.row[0].isdigit():
                    self.malformed = True
                else:
                    self.rows.append(tuple(self.row))
        elif tag == "table":
            self.complete |= self.students
            self.students = False


def request(url, marker):
    kind = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    conn = kind(url.hostname, url.port, timeout=4)
    try:
        path = (url.path or "/") + ("?" + url.query if url.query else "")
        conn.request("GET", path, headers={"Connection": "close", "Cache-Control": "no-cache"})
        response = conn.getresponse()  # http.client never follows a redirect
        az = response.getheader("X-Serving-AZ")
        sample = {"http": response.status, "az": az if az in (A, B) else None}
        if response.status != 200:
            return dict(sample, status="http-error"), None
        body = response.read(2_000_001)
        page = Page()
        if len(body) <= 2_000_000:
            page.feed(body.decode("utf-8", "replace"))
        if not (page.heading and page.connected and page.complete) or page.malformed:
            return dict(sample, status="unexpected-page"), None
        if len({r[0] for r in page.rows}) != len(page.rows):
            return dict(sample, status="duplicate-id"), None
        sample["row_count"] = len(page.rows)
        rows = [r for r in page.rows if r[1] == marker]
        if len(rows) != 1:
            return dict(sample, status="marker-not-verified"), None
        return dict(sample, status="ok" if sample["az"] else "missing-az"), sorted(page.rows)
    except (OSError, ValueError, http.client.HTTPException):
        return {"http": None, "az": None, "status": "request-failed"}, None
    finally:
        conn.close()


def aws(*parts):
    cmd = ["aws", *parts, "--region", "us-east-1", "--output", "json",
           "--no-cli-pager", "--no-cli-auto-prompt"]
    result = subprocess.run(cmd, capture_output=True, check=True, timeout=6)
    return json.loads(result.stdout)


def zones_match(args):
    try:
        data = aws("ec2", "describe-instances", "--instance-ids", args.primary_id, args.dr_id)
        zones = {i["InstanceId"]: i["Placement"]["AvailabilityZone"]
                 for r in data["Reservations"] for i in r["Instances"]}
        return zones == {args.primary_id: A, args.dr_id: B}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return False


def route_matches(args):
    """Require the dedicated ALB DNS name and one unambiguous forwarding path."""
    try:
        groups = aws("elbv2", "describe-target-groups", "--target-group-arns",
                     args.target_group)["TargetGroups"]
        group, = groups
        arn, = group["LoadBalancerArns"]
        if group["TargetType"] != "instance" or group["HealthCheckPath"] != "/index.php":
            return False
        lb, = aws("elbv2", "describe-load-balancers", "--load-balancer-arns", arn)["LoadBalancers"]
        if (lb["Type"] != "application" or lb["DNSName"].lower() != args.url.hostname or
                {z["ZoneName"] for z in lb["AvailabilityZones"]} != {A, B}):
            return False
        scheme = args.url.scheme
        port = args.url.port or (443 if scheme == "https" else 80)
        listeners = aws("elbv2", "describe-listeners", "--load-balancer-arn", arn)["Listeners"]
        listener, = [l for l in listeners if l["Protocol"].lower() == scheme and l["Port"] == port]
        rule, = aws("elbv2", "describe-rules", "--listener-arn", listener["ListenerArn"])["Rules"]
        action, = rule["Actions"]
        if not rule["IsDefault"] or action["Type"] != "forward":
            return False
        destinations = action.get("ForwardConfig", {}).get("TargetGroups", [action])
        return [d["TargetGroupArn"] for d in destinations] == [args.target_group]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return False


def health(args):
    try:
        data = aws("elbv2", "describe-target-health", "--target-group-arn", args.target_group)
        targets = data["TargetHealthDescriptions"]
        states = {t["Target"]["Id"]: t["TargetHealth"]["State"] for t in targets
                  if t["Target"]["Port"] == args.port}
        if len(targets) != 2 or set(states) != {args.primary_id, args.dr_id}:
            return "unexpected-targets", "unknown"
        allowed = ("initial", "healthy", "unhealthy", "unused", "draining", "unavailable")
        if all(s in allowed for s in states.values()):
            return states[args.primary_id], states[args.dr_id]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        pass
    return "unknown", "unknown"


def run(args, report):
    if not zones_match(args):
        return "cannot-verify-ec2-zones"
    if not route_matches(args):
        return "cannot-verify-dedicated-alb-route"
    for attempt in range(10):
        state, dr = health(args)
        baseline, row = request(args.url, args.marker)
        report["baseline"] = dict(baseline, primary=state, dr=dr, utc=now().isoformat())
        if state != "healthy" or dr != "healthy" or baseline["status"] != "ok":
            return "baseline-failed"
        if baseline["az"] == A:
            break
        time.sleep(2)
    else:
        return "no-primary-page"
    if any(stamp and stamp > now() for stamp in (args.ack_utc, args.before_utc)):
        return "invalid-marker-clock"
    ready = time.monotonic()
    input("Primary and marker verified. Press Enter at fault initiation within 60 s (UTC t0). ")
    start, fault = time.monotonic(), now()
    if start - ready > 60:
        return "stale-baseline"
    report["fault_utc"] = fault.isoformat()
    samples = report["samples"] = []
    streak = web_streak = 0
    while time.monotonic() - start < args.timeout:
        tick = time.monotonic()
        state, dr = health(args)
        excluded = state == "unhealthy" and dr == "healthy"
        if excluded:
            report.setdefault("first_exclusion_s", round(time.monotonic() - start, 3))
        sample, recovered = request(args.url, args.marker)
        elapsed = round(time.monotonic() - start, 3)
        if recovered is not None and recovered != row:
            sample["status"] = "rows-changed"
        if elapsed > args.timeout:
            break
        sample.update(utc=now().isoformat(), elapsed_s=elapsed, primary=state, dr=dr)
        samples.append(sample)
        web_ok = excluded and sample["az"] == B and "row_count" in sample
        web_streak = web_streak + 1 if web_ok else 0
        if web_streak == 3:
            report.setdefault("web_confirmed_s", elapsed)
        streak = streak + 1 if web_ok and sample["status"] == "ok" else 0
        print(elapsed, state, sample["az"], sample["status"], f"{streak}/3", flush=True)
        if streak == 3:
            report["first_of_three_dr_s"] = samples[-3]["elapsed_s"]
            report["rto_confirmed_dr_s"] = elapsed
            report["marker_row_matched"] = True
            report["all_displayed_rows_matched"] = True
            for name, stamp in (("ack_age", args.ack_utc), ("marker_age_upper_bound", args.before_utc)):
                if stamp:
                    report[name + "_s"] = round((fault - stamp).total_seconds(), 6)
            return "pass"
        time.sleep(max(0, tick + 2 - time.monotonic()))
    return "data-not-confirmed" if "web_confirmed_s" in report else "timeout"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", type=urlsplit)
    parser.add_argument("--marker", required=True)
    parser.add_argument("--primary-id", required=True)
    parser.add_argument("--dr-id", required=True)
    parser.add_argument("--port", type=int, default=80, help="target port, default 80")
    parser.add_argument("--target-group", required=True)
    parser.add_argument("--before-utc", type=utc, help="UTC timestamp just before the marker INSERT")
    parser.add_argument("--ack-utc", type=utc, help="UTC timestamp just after the marker COMMIT")
    parser.add_argument("--timeout", type=int, default=180, help="post-fault seconds")
    parser.add_argument("--out", default="member4-run-" + now().strftime("%Y%m%dT%H%M%SZ") + ".json")
    args = parser.parse_args()
    u = args.url
    if (u.scheme not in ("http", "https") or not u.hostname or u.username is not None
            or u.fragment or u.query or u.path != "/index.php"):
        parser.error("use the ALB HTTP(S) DNS URL ending in /index.php without credentials or query")
    try:
        _ = u.port
    except ValueError:
        parser.error("invalid port")
    if not re.fullmatch(r"arn:aws:elasticloadbalancing:us-east-1:\d{12}:targetgroup/[\w-]+/[a-f0-9]{16}", args.target_group):
        parser.error("expected a us-east-1 target group ARN")
    ids = {args.primary_id, args.dr_id}
    if len(ids) != 2 or not all(re.fullmatch(r"i-([0-9a-f]{8}|[0-9a-f]{17})", i) for i in ids):
        parser.error("expected two distinct EC2 instance IDs")
    if not (1 <= args.port <= 65535) or args.timeout < 1:
        parser.error("expected valid port and positive timeout")
    if bool(args.before_utc) != bool(args.ack_utc):
        parser.error("supply both marker timestamps or omit both")
    if args.before_utc and args.ack_utc and args.before_utc > args.ack_utc:
        parser.error("pre-insert timestamp must precede acknowledgment")
    report = {"result": "interrupted", "scope": "ALB and displayed student rows",
              "marker_before_utc": args.before_utc.isoformat() if args.before_utc else None,
              "marker_ack_utc": args.ack_utc.isoformat() if args.ack_utc else None,
              "recovery_point_evidence": "unmeasured",
              "note": "Elapsed times measure validation. Sampling cannot establish uninterrupted service."}
    try:
        stream = open(args.out, "x", encoding="utf-8")
    except OSError:
        parser.error("choose a writable, new report path with --out")
    with stream as out:
        try:
            report["result"] = run(args, report)
            if report["result"] == "pass" and args.ack_utc:
                report["recovery_point_evidence"] = "surviving marker age bracket only"
        except (KeyboardInterrupt, EOFError):
            pass
        except (OSError, ValueError):
            report["result"] = "measurement-error"
        finally:
            report["failed_samples"] = sum(s["status"] != "ok" for s in report.get("samples", []))
            json.dump(report, out, indent=2)
    print(report["result"], args.out)
    return 0 if report["result"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
