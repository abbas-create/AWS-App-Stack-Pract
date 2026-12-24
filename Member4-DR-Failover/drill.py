"""Measure 1a Apache loss and recovery from 1b using SSM and the dedicated ALB.

Call only after app_setup has staged web_host.py, probe.py and the AZ labels
on both hosts. The caller must freeze writes and authorize the outage first.
No database failover is initiated or inferred by this web-tier test.
"""

import json
import re
import shlex
import time
from datetime import datetime, timezone

from app_setup import send, wait
from probe import A, B, utc


HOST = "/run/csc492-member4"
EXCLUDED = ("unhealthy", "healthy")
HEALTHY = ("healthy", "healthy")


def _check(condition, message):
    if not condition:
        raise RuntimeError(message)


def _route(elb, dns, tg):
    group, = elb.describe_target_groups(TargetGroupArns=[tg])["TargetGroups"]
    arn, = group["LoadBalancerArns"]
    lb, = elb.describe_load_balancers(LoadBalancerArns=[arn])["LoadBalancers"]
    _check(lb["Type"] == "application" and lb["DNSName"].lower() == dns.lower()
           and {z["ZoneName"] for z in lb["AvailabilityZones"]} == {A, B}
           and group["TargetType"] == "instance" and group["HealthCheckPath"] == "/index.php"
           and group["HealthCheckProtocol"] == "HTTP" and group["Matcher"]["HttpCode"] == "200",
           "Expected the dedicated two-zone ALB and HTTP 200 health check")
    listeners = elb.describe_listeners(LoadBalancerArn=arn)["Listeners"]
    listener, = [l for l in listeners if l["Port"] == 80 and l["Protocol"] == "HTTP"]
    rule, = elb.describe_rules(ListenerArn=listener["ListenerArn"])["Rules"]
    action, = rule["Actions"]
    groups = action.get("ForwardConfig", {}).get("TargetGroups", [action])
    _check(rule["IsDefault"] and action["Type"] == "forward"
           and [g["TargetGroupArn"] for g in groups] == [tg], "Ambiguous ALB forwarding rule")
    attrs = {a["Key"]: a["Value"] for a in
             elb.describe_target_group_attributes(TargetGroupArn=tg)["Attributes"]}
    _check(attrs.get("load_balancing.cross_zone.enabled") != "false"
           and attrs.get("target_group_health.unhealthy_state_routing.minimum_healthy_targets.count", "1") == "1"
           and attrs.get("target_group_health.unhealthy_state_routing.minimum_healthy_targets.percentage", "off") == "off",
           "Unexpected cross-zone or fail-open configuration")
    return group


def _health(elb, tg, primary, standby):
    targets = elb.describe_target_health(TargetGroupArn=tg)["TargetHealthDescriptions"]
    by_id = {t["Target"]["Id"]: t["TargetHealth"]["State"] for t in targets
             if t["Target"]["Port"] == 80 and
             t.get("AdministrativeOverride", {}).get("State", "no_override") == "no_override"}
    _check(len(targets) == 2 and set(by_id) == {primary, standby}, "Unexpected targets or override")
    return by_id[primary], by_id[standby]


# The sampler runs on the standby. Only already-validated counts, status
# codes, zones and timestamps leave the host. Do not print student fields.
_SAMPLER = r"""
import hashlib, json, sys, time
from urllib.parse import urlsplit
from probe import now, request, A, B
from web_host import identity

host, dns, marker, count, digest, attempts, both = json.loads(sys.argv[1])
if identity() != (host, B):
    raise RuntimeError("Observer identity mismatch")
url = urlsplit("http://" + dns + "/index.php")
seen = set()
results = []
for index in range(attempts):
    tick = time.monotonic()
    started = now().isoformat()
    sample, rows = request(url, marker)
    if rows is not None:
        encoded = json.dumps(rows, separators=(",", ":")).encode()
        if len(rows) != count or hashlib.sha256(encoded).hexdigest() != digest:
            sample["status"] = "rows-changed"
    sample.update(start_utc=started, utc=now().isoformat())
    results.append(sample)
    if both:
        if sample["status"] != "ok":
            break
        seen.add(sample["az"])
        if len(seen) == 2:
            break
    if index + 1 < attempts:
        time.sleep(max(0, tick + (0.3 if both else 1.0) - time.monotonic()))
print(json.dumps(results, separators=(",", ":")))
"""


def _sampler(standby, dns, marker, n, both=False):
    params = json.dumps([standby, dns, marker["marker"], int(marker["row_count"]),
                         marker["digest"], n, both], ensure_ascii=True)
    return "set -eu\ncd " + HOST + "\npython3 - " + shlex.quote(params) + " <<'PY'\n" + _SAMPLER + "\nPY\n"


def _command(ssm, host, script):
    return wait(ssm, host, send(ssm, host, script, timeout=60), timeout=75)


def _synced(ssm, host, zone):
    script = f"""set -eu
cd {HOST}
python3 - <<'PY'
import subprocess
from web_host import identity
if identity() != ({host!r}, {zone!r}):
    raise RuntimeError("Host identity mismatch")
tracking = subprocess.check_output(["chronyc", "-n", "tracking"], text=True)
if not any(line.startswith("Leap status") and line.endswith("Normal") for line in tracking.splitlines()):
    raise RuntimeError("Unsynchronized host clock")
print("synchronized")
PY
"""
    _check(_command(ssm, host, script).strip() == "synchronized", "Host or clock check failed")


def _responses(output):
    batch = json.loads(output)
    _check(isinstance(batch, list) and batch, "No ALB probe samples")
    for sample in batch:
        _check(sample["az"] in (A, B, None) and
               sample["status"] in {"ok", "request-failed", "http-error", "unexpected-page",
                                    "duplicate-id", "marker-not-verified", "missing-az", "rows-changed"}
               and utc(sample["start_utc"]) <= utc(sample["utc"]), "Invalid probe sample")
    return batch


def _time_in(output, label):
    match = re.search(re.escape(label) + r" ([0-9T:.+Z-]+)", output)
    _check(match, "Missing host timestamp")
    return utc(match[1])


def drill(ssm, elb, primary, standby, dns, tg, marker, emit):
    """Return sanitized metrics, or raise after attempting failback on error."""
    _check(primary != standby and all(re.fullmatch(r"i-[a-f0-9]{8}(?:[a-f0-9]{9})?", host)
                                     for host in (primary, standby)), "Invalid lab instances")
    _check(re.fullmatch(r"[A-Za-z0-9-]+\.us-east-1\.elb\.amazonaws\.com", dns, re.I)
           and tg.startswith("arn:aws:elasticloadbalancing:us-east-1:"), "Unexpected region or DNS")
    before, ack = (utc(marker[key]) for key in ("before_utc", "ack_utc"))
    _check(before <= ack and marker["marker"] and int(marker["row_count"]) > 0
           and re.fullmatch(r"[0-9a-f]{64}", marker["digest"]), "Invalid marker evidence")
    config = _route(elb, dns, tg)
    emit("drill_route", interval_s=config["HealthCheckIntervalSeconds"],
         healthy_threshold=config["HealthyThresholdCount"], unhealthy_threshold=config["UnhealthyThresholdCount"])
    _synced(ssm, primary, A)
    _synced(ssm, standby, B)

    def health(phase):
        states = _health(elb, tg, primary, standby)
        emit("target_health", phase=phase, primary=states[0], standby=states[1],
             observer_utc=datetime.now(timezone.utc).isoformat())
        return states

    def normal(phase):
        deadline = time.monotonic() + 120
        while health(phase) != HEALTHY:
            _check(time.monotonic() < deadline, "Both web targets did not become healthy")
            time.sleep(3)
        samples = _responses(_command(ssm, standby, _sampler(standby, dns, marker, 20, both=True)))
        emit("alb_samples", phase=phase, samples=samples)
        _check({s["az"] for s in samples} == {A, B} and all(s["status"] == "ok" for s in samples)
               and health(phase) == HEALTHY, "Could not verify both AZs and all displayed rows")
        return samples[-1]

    baseline = normal("baseline")
    _check(ack <= utc(baseline["utc"]), "Marker acknowledgment is later than the baseline")
    control = f"python3 {HOST}/web_host.py"
    pending = send(ssm, standby, _sampler(standby, dns, marker, 5), timeout=60)
    time.sleep(1)
    samples = []
    deadline = time.monotonic() + 110
    try:
        emit("fault_dispatch", scope="1a Apache only, 5-minute host restart timer")
        stop = _command(ssm, primary, f"printf 'STOP-1A\\n' | {control} fault {primary}")
        fault = _time_in(stop, "Stop requested UTC")
        stopped = _time_in(stop, A + " fault complete UTC")
        _check(ack <= fault <= stopped, "Inconsistent fault timestamps")
        emit("apache_stopped", fault_utc=fault.isoformat(), stopped_utc=stopped.isoformat())
        # First batch spans the requested fault. Only subsequent batches
        # bracketed by confirmed exclusion qualify for the recovery time.
        states = None
        while time.monotonic() < deadline:
            batch = _responses(wait(ssm, standby, pending, timeout=65))
            samples.extend(batch)
            emit("alb_samples", phase="fault", samples=batch)
            current = health("fault")
            _check(current[1] == "healthy", "Standby lost target health")
            if (states == current == EXCLUDED and len(batch) == 3
                    and all(s["az"] == B and s["status"] == "ok" and s["http"] == 200
                            and utc(s["start_utc"]) >= stopped for s in batch)):
                break
            states = current
            pending = send(ssm, standby, _sampler(standby, dns, marker, 3), timeout=60)
        else:
            raise RuntimeError("No three verified DR responses during confirmed exclusion")
        metrics = {
            "scope": "web tier and displayed rows only",
            "fault_utc": fault.isoformat(), "stopped_utc": stopped.isoformat(),
            "confirmed_utc": batch[-1]["utc"],
            "first_of_three_dr_s": (utc(batch[0]["utc"]) - fault).total_seconds(),
            "rto_confirmed_dr_s": (utc(batch[-1]["utc"]) - fault).total_seconds(),
            "marker_before_utc": before.isoformat(), "marker_ack_utc": ack.isoformat(),
            "ack_age_s": (fault - ack).total_seconds(),
            "marker_age_upper_bound_s": (fault - before).total_seconds(),
            "recovery_point_evidence": "surviving marker age only, not database failover RPO",
            "row_count": int(marker["row_count"]), "observed_missing_rows": 0,
            "all_displayed_rows_matched": True, "marker_row_matched": True,
            "fault_samples": sum(utc(s["start_utc"]) >= fault for s in samples),
            "failed_samples": sum(s["status"] != "ok" and utc(s["start_utc"]) >= fault for s in samples),
        }
        emit("dr_confirmed", **metrics)
    finally:
        restored = _command(ssm, primary, f"{control} recover {primary}")
        emit("apache_started", recovered_utc=_time_in(restored, A + " recover complete UTC").isoformat())
        last = normal("failback")
        emit("failback_confirmed", confirmed_utc=last["utc"], both_healthy=True, rows_matched=True)
    return dict(metrics, result="pass", failback_confirmed_utc=last["utc"])
