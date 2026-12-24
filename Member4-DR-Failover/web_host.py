"""On-host controls for two dedicated Amazon Linux 2023 lab web servers only."""

import argparse
import http.client
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

PRIMARY, DR = "us-east-1a", "us-east-1b"
HEADER = Path("/etc/httpd/conf.d/zz-csc492-member4.conf")
UNIT = "csc492-member4-restart"
SYSTEMCTL = "/usr/bin/systemctl"


def command(*argv):
    subprocess.run(argv, check=True, timeout=30)


def identity():
    # IMDSv2 requests stay on the host. Never print or persist the session token.
    def read(method, path, headers):
        connection = http.client.HTTPConnection("169.254.169.254", timeout=2)
        try:
            connection.request(method, "/latest/" + path, headers=headers)
            result = connection.getresponse()
            if result.status != 200:
                raise RuntimeError("EC2 metadata unavailable")
            return result.read(2048).decode("ascii").strip()
        finally:
            connection.close()

    token = read("PUT", "api/token", {"X-aws-ec2-metadata-token-ttl-seconds": "30"})
    headers = {"X-aws-ec2-metadata-token": token}
    return (read("GET", "meta-data/instance-id", headers),
            read("GET", "meta-data/placement/availability-zone", headers))


def reload_httpd():
    command("/usr/sbin/httpd", "-t")
    command(SYSTEMCTL, "reload", "httpd")


def control(action, expected):
    if os.geteuid() != 0:
        raise RuntimeError("Use sudo on the designated lab host")
    instance, az = identity()
    if instance != expected or az not in (PRIMARY, DR):
        raise RuntimeError("Instance or zone mismatch")
    line = f'Header always set X-Serving-AZ "{az}"\n'
    if action == "label":
        command(SYSTEMCTL, "is-active", "--quiet", "httpd")
        with HEADER.open("x", encoding="ascii") as out:
            out.write(line)
        try:
            reload_httpd()
        except Exception:
            HEADER.unlink()
            reload_httpd()
            raise
    elif action == "unlabel":
        if HEADER.is_symlink() or HEADER.read_text(encoding="ascii") != line:
            raise RuntimeError("Refusing to remove an unrecognized file")
        HEADER.unlink()
        reload_httpd()
    elif action == "recover":
        if az != PRIMARY:
            raise RuntimeError("Recovery command is only for 1a")
        command(SYSTEMCTL, "start", "httpd")
        command(SYSTEMCTL, "is-active", "--quiet", "httpd")
        # A completed transient timer may already be gone.
        subprocess.run([SYSTEMCTL, "stop", UNIT + ".timer"], check=False, timeout=10)
    elif action == "fault":
        if az != PRIMARY or HEADER.read_text(encoding="ascii") != line:
            raise RuntimeError("Fault requires the labelled 1a primary")
        command(SYSTEMCTL, "is-active", "--quiet", "httpd")
        command("/usr/sbin/httpd", "-t")
        if input("Confirm healthy 1b and frozen writes. Type STOP-1A to continue: ") != "STOP-1A":
            raise RuntimeError("Cancelled before outage")
        # Do not stop Apache if the independent restart timer cannot be armed.
        command("/usr/bin/systemd-run", "--unit=" + UNIT, "--on-active=5min",
                "--timer-property=AccuracySec=1s", SYSTEMCTL, "start", "httpd")
        command(SYSTEMCTL, "is-active", "--quiet", UNIT + ".timer")
        print("Stop requested UTC", datetime.now(timezone.utc).isoformat(), flush=True)
        command(SYSTEMCTL, "stop", "httpd")
    print(az, action, "complete UTC", datetime.now(timezone.utc).isoformat())


if __name__ == "__main__":
    if not sys.platform.startswith("linux"):
        sys.exit("This helper runs only on the designated Amazon Linux lab hosts.")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["label", "fault", "recover", "unlabel"])
    cli.add_argument("expected_instance_id")
    args = cli.parse_args()
    try:
        control(args.action, args.expected_instance_id)
    except (OSError, RuntimeError, subprocess.SubprocessError, http.client.HTTPException, EOFError) as error:
        sys.exit(f"Stopped: {error}. Check Apache and the timer on the intended host.")
