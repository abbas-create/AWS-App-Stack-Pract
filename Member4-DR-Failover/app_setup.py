"""Stage only the CSC492 app and Member 4 helpers on fresh, isolated AL2023 hosts.

Call from a trusted operator with an existing boto3 SSM client in us-east-1.
The instance profile must read the designated SecureString and decrypt it.
No credentials are shipped in Run Command parameters or returned as output.
"""

import base64
import inspect
import json
from pathlib import Path
import re
import time
import zlib

HERE = Path(__file__).resolve().parent
INSTANCE = re.compile(r"i-(?:[a-f0-9]{8}|[a-f0-9]{17})")


def send(ssm, instance, script, timeout=180):
    """Send one command to an exact host. The caller must never embed secrets."""
    if ssm.meta.region_name != "us-east-1" or not INSTANCE.fullmatch(instance):
        raise ValueError("Expected a us-east-1 client and an exact EC2 instance ID")
    if not isinstance(timeout, int) or not 30 <= timeout <= 3600 or not script.strip():
        raise ValueError("Provide a nonempty command with execution timeout 30–3600 s")
    result = ssm.send_command(
        DocumentName="AWS-RunShellScript", InstanceIds=[instance], TimeoutSeconds=30,
        Parameters={"commands": [script], "executionTimeout": [str(timeout)]})
    return result["Command"]["CommandId"]


def wait(ssm, instance, cmd_id, timeout=200):
    """Wait for one invocation. Never resend an ambiguous command or print raw errors."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            event = ssm.get_command_invocation(InstanceId=instance, CommandId=cmd_id)
        except ssm.exceptions.InvocationDoesNotExist:
            time.sleep(1)
            continue
        status = event["Status"]
        if status == "Success" and event["ResponseCode"] == 0:
            return event.get("StandardOutputContent", "")
        if status not in ("Pending", "InProgress", "Delayed", "Cancelling"):
            error = event.get("StandardErrorContent", "")
            phase = re.search(r"^M4 stage: ([a-z0-9-]{1,48})$", error, re.M)
            raise RuntimeError("SSM invocation " + status + " at " +
                               (phase[1] if phase else "unreported stage"))
        time.sleep(1)
    raise TimeoutError("SSM invocation may still be running. Inspect it before retrying.")


# The checked-in Member 1 PHP file has two displaced lines before its PHP tag.
# Rebuild just the damaged statement and use verified TLS and UTC on the staged copy.
def _page(text):
    tail = "r, created_at FROM students ORDER BY id');\n} catch (mysqli_sql_exception $e) {"
    prefix = "$result = $conn->query('SELECT id, name, majo"
    if text.startswith(tail + "<?php"):
        text = text[len(tail):].replace(prefix + "\n", prefix + tail + "\n", 1)
    connect = "$conn = new mysqli($config['host'], $config['user'], $config['password'], $config['database']);"
    if not (text.startswith("<?php") and text.count(connect) == 1 and prefix + tail in text):
        raise ValueError("Review the changed Member 1 PHP before staging it")
    return text.replace(connect, """$conn = mysqli_init();
    $conn->ssl_set(null, null, '/run/csc492-member4/rds-ca.pem', null, null);
    $conn->options(MYSQLI_OPT_SSL_VERIFY_SERVER_CERT, true);
    $conn->real_connect($config['host'], $config['user'], $config['password'],
                        $config['database'], 3306, null, MYSQLI_CLIENT_SSL);
    $conn->query("SET SESSION time_zone = '+00:00'");""")


_SQL_CLIENT = r"""<?php
mysqli_report(MYSQLI_REPORT_ERROR | MYSQLI_REPORT_STRICT);
$p = json_decode(stream_get_contents(STDIN), true, 512, JSON_THROW_ON_ERROR);
function connect_lab($user, $pw) {
    global $p;
    $db = mysqli_init();
    $db->options(MYSQLI_OPT_CONNECT_TIMEOUT, 8);
    $db->ssl_set(null, null, '/run/csc492-member4/rds-ca.pem', null, null);
    $db->options(MYSQLI_OPT_SSL_VERIFY_SERVER_CERT, true);
    $db->real_connect($p['host'], $user, $pw, null, 3306, null, MYSQLI_CLIENT_SSL);
    $db->set_charset('utf8mb4');
    $db->query("SET SESSION time_zone = '+00:00'");
    return $db;
}
function batch_lab($db, $script) {
    // These two reviewed SQL files have no semicolons inside string literals.
    $result = null;
    foreach (explode(';', preg_replace('/^\s*--.*$/m', '', $script)) as $stmt) {
        if (trim($stmt) !== '') $result = $db->query($stmt);
    }
    return $result;
}
try {
    $evidence = [];
    if ($p['primary']) {
        $db = connect_lab('dbadmin', $p['admin']);
        $count = $db->query("SELECT COUNT(*) FROM information_schema.tables
            WHERE table_schema='studentdb' AND table_name='students'")->fetch_row();
        if ((int)$count[0] !== 0) exit(41);
        $db->query("CREATE USER 'webapp'@'%' IDENTIFIED BY '" . $p['web'] . "' REQUIRE SSL");
        batch_lab($db, $p['seed']);
        $db->query("GRANT SELECT ON studentdb.students TO 'webapp'@'%'");
        $evidence = batch_lab($db, $p['marker_sql'])->fetch_assoc();
        if (!$evidence) exit(42);
        $db->close();
    }
    $web = connect_lab('webapp', $p['web']);
    $rows = $web->query('SELECT id,name,major,created_at FROM studentdb.students ORDER BY id');
    echo json_encode([$evidence, $rows->fetch_all(MYSQLI_NUM)], JSON_THROW_ON_ERROR);
} catch (Throwable $e) {
    fwrite(STDERR, (string)(int)$e->getCode());
    exit(43);
}
"""


def _on_host(encoded):
    """Sent as Python source. Keep local secrets only in memory or protected tmpfs."""
    import base64
    import grp
    import hashlib
    import hmac
    import json
    import os
    from pathlib import Path
    import re
    import subprocess
    import sys
    import urllib.parse
    import zlib

    def cmd(*args, stdin=None, timeout=25):
        return subprocess.run(args, input=stdin, capture_output=True, timeout=timeout,
                              check=True, text=True).stdout

    def create(path, data, mode, group=0):
        with path.open("x", encoding="utf-8") as stream:
            stream.write(data)
        os.chown(path, 0, group)
        path.chmod(mode)

    step = "host-preflight"
    try:
        p = json.loads(zlib.decompress(base64.b64decode(encoded)))
        os.umask(0o077)
        az = "us-east-1a" if p["primary"] else "us-east-1b"
        root = Path("/run/csc492-member4")
        config = Path("/etc/csc492/db.php")
        page = Path("/var/www/html/index.php")
        if os.geteuid() != 0 or any(os.path.lexists(x) for x in (config, page, root)):
            raise RuntimeError()
        if config.parent.is_symlink() or cmd("findmnt", "-no", "FSTYPE", "/run").strip() != "tmpfs":
            raise RuntimeError()
        cmd("systemctl", "is-active", "--quiet", "httpd")
        cmd("systemctl", "is-active", "--quiet", "php-fpm")
        gid = grp.getgrnam("apache").gr_gid
        root.mkdir(mode=0o700)
        os.chown(root, 0, gid)
        root.chmod(0o750)
        for name in ("web_host.py", "probe.py", "check.php", "index.php"):
            create(root / name, p[name], 0o600)
        sys.path.insert(0, str(root))
        import web_host
        import probe
        step = "instance-and-zone"
        if web_host.identity() != (p["instance"], az) or os.path.lexists(web_host.HEADER):
            raise RuntimeError()
        step = "php-preflight"
        for name in ("check.php", "index.php"):
            cmd("php", "-l", str(root / name))
        cmd("php", "-r", "exit(extension_loaded('mysqli') ? 0 : 1);")
        step = "rds-ca"
        bundle = cmd("curl", "-fsS", "--max-time", "10", "--retry", "1",
                     "https://truststore.pki.rds.amazonaws.com/us-east-1/us-east-1-bundle.pem")
        if "-----BEGIN CERTIFICATE-----" not in bundle:
            raise RuntimeError()
        create(root / "rds-ca.pem", bundle, 0o640, gid)
        step = "instance-role-securestring"
        data = subprocess.run(
            ["aws", "ssm", "get-parameter", "--name", p["parameter"], "--with-decryption",
             "--region", "us-east-1", "--output", "json", "--no-cli-pager"],
            env={"PATH": "/usr/local/bin:/usr/bin:/bin", "AWS_CONFIG_FILE": "/dev/null",
                 "AWS_SHARED_CREDENTIALS_FILE": "/dev/null"},
            capture_output=True, check=True, timeout=25).stdout
        parameter = json.loads(data)["Parameter"]
        admin = parameter["Value"]
        if parameter["Type"] != "SecureString" or not re.fullmatch(r"[a-zA-Z0-9]{30}", admin):
            raise RuntimeError()
        web = "W4!a" + hmac.new(admin.encode(), b"csc492-lab-read-only", "sha256").hexdigest()[:36]
        sql = {"host": p["host"], "primary": p["primary"], "web": web}
        if p["primary"]:
            sql.update(admin=admin, seed=p["seed"], marker_sql=p["marker_sql"])
        step = "sql"
        try:
            result = cmd("php", "-d", "display_errors=0", "-d", "log_errors=0",
                         str(root / "check.php"), stdin=json.dumps(sql), timeout=50)
        except subprocess.CalledProcessError as failure:
            code = failure.stderr.strip()
            step = "sql-" + (code if re.fullmatch(r"\d{1,5}", code) else "exit-" + str(failure.returncode))
            raise
        evidence, records = json.loads(result)
        rows = sorted(tuple(map(str, row)) for row in records)
        step = "verify-rows"
        marker, = [r[1] for r in rows if r[2] == "DR verification" and
                   re.fullmatch(r"M4-\d{8}T\d{12}Z", r[1])]
        report = {"marker": marker, "row_count": len(rows),
                  "digest": hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()}
        if p["primary"]:
            if marker != evidence["marker_name"] or len(rows) != 6:
                raise RuntimeError()
            for field in ("before_utc", "ack_utc"):
                probe.utc(evidence[field])
                report[field] = evidence[field]
        step = "private-app-config"
        if not config.parent.exists():
            config.parent.mkdir()
            os.chown(config.parent, 0, gid)
            config.parent.chmod(0o750)
        private = root / "db.php"
        create(private, "<?php return ['host'=>'" + p["host"] + "', 'user'=>'webapp', "
               "'password'=>'" + web + "', 'database'=>'studentdb'];\n", 0o640, gid)
        config.symlink_to(private)
        create(page, p["index.php"], 0o644)
        step = "apache-label"
        cmd("python3", "-B", str(root / "web_host.py"), "label", p["instance"])
        step = "verify-local-page"
        sample, actual = probe.request(urllib.parse.urlsplit("http://127.0.0.1/index.php"), marker)
        if sample["status"] != "ok" or sample["az"] != az or actual != rows:
            raise RuntimeError()
        print(json.dumps(report))
    except Exception:
        print("M4 stage: " + step, file=sys.stderr)
        sys.exit(1)


def setup(ssm, instance, hostname, parameter, primary, team_root):
    """Prepare a fresh web host. Primary seed is one-shot. DR performs no DB writes."""
    if not isinstance(primary, bool) or not INSTANCE.fullmatch(instance):
        raise ValueError("Pass an explicit primary flag and EC2 instance ID")
    if not re.fullmatch(r"[A-Za-z0-9.-]+\.us-east-1\.rds\.amazonaws\.com", hostname):
        raise ValueError("Expected a us-east-1 RDS DNS endpoint without a port")
    if not re.fullmatch(r"/[A-Za-z0-9_/.-]+", parameter):
        raise ValueError("Expected an absolute SecureString parameter path")
    source = Path(team_root) / "Member1-Primary-Stack"
    payload = {"instance": instance, "host": hostname, "parameter": parameter, "primary": primary,
               "index.php": _page((source / "index.php").read_text(encoding="utf-8")),
               "check.php": _SQL_CLIENT}
    for name in ("web_host.py", "probe.py"):
        payload[name] = (HERE / name).read_text(encoding="utf-8")
    if primary:
        payload["seed"] = (source / "database.sql").read_text(encoding="utf-8")
        payload["marker_sql"] = (HERE / "marker.sql").read_text(encoding="utf-8")
    data = base64.b64encode(zlib.compress(json.dumps(payload).encode(), 9)).decode()
    script = ("set -eu\numask 077\nulimit -c 0\npython3 -B - <<'M4_PY'\n" +
              inspect.getsource(_on_host) + "\n_on_host('" + data + "')\nM4_PY\n")
    return json.loads(wait(ssm, instance, send(ssm, instance, script)))
