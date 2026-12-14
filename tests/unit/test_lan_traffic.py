"""The LAN site's nightly traffic counts: what is counted, and what never reaches the file."""
from __future__ import annotations

import gzip
import importlib.util
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ktp_lan_traffic", ROOT / "scripts" / "ktp-lan-traffic.py")
traffic = importlib.util.module_from_spec(spec)
sys.modules["ktp_lan_traffic"] = traffic
spec.loader.exec_module(traffic)

PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile/15E148 Safari/604.1"
DESK = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
STAFF = "Mozilla/5.0 (X11; Linux x86_64) Firefox/133.0"
BOT = "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)"
TOKEN = "Zq3xT9vL0aB7mN2pR5sK8wY1"


def line(day, addr, path, status=200, ua=DESK, src="", ref="", method="GET", hh="12"):
    return (f'{day}T{hh}:00:00-05:00 {addr} "{method} {path}" {status} 512 '
            f'"{src}" "{ref}" "{ua}" "dodworldseries.com"\n')


def fixture(tmp_path):
    a, b, c, d = "198.51.100.7", "203.0.113.9", "192.0.2.44", "198.51.100.200"
    today = [
        line("2026-12-11", a, "/", ref="www.google.com"),
        line("2026-12-11", a, "/teams", ref="dodworldseries.com"),
        line("2026-12-11", a, "/static/chrome.css"),
        line("2026-12-11", a, "/api/session"),
        line("2026-12-11", b, "/registration", ua=PHONE, src="discord", status=302),
        line("2026-12-11", b, "/registration", ua=PHONE),
        line("2026-12-11", b, f"/invite/{TOKEN}", ua=PHONE),
        line("2026-12-11", b, "/free-agents/me", ua=PHONE),
        line("2026-12-11", b, "/team/12", ua=PHONE, src="nonsense"),
        line("2026-12-11", c, "/teams", ua=STAFF),
        line("2026-12-11", c, "/admin/registration", ua=STAFF),
        line("2026-12-11", a, "/wp-login.php", status=404),
        line("2026-12-11", a, "/schedule", status=502),
        line("2026-12-11", d, "/teams", ua=BOT, src="discord"),
        line("2026-12-11", a, "/register", method="POST", status=303),
        line("2026-12-12", a, "/", hh="00"),
        "this is not a log line\n",
    ]
    older = [line("2026-12-10", a, "/rules"), line("2026-12-09", a, "/venue")]
    log = tmp_path / "site.access.log"
    log.write_text("".join(today), encoding="utf-8")
    with gzip.open(str(log) + ".2.gz", "wt", encoding="utf-8") as fh:
        fh.write("".join(older))
    return log


def run(tmp_path, out=None, today="2026-12-12"):
    log = fixture(tmp_path)
    out = out or tmp_path / "insights" / "daily.jsonl"
    rc = traffic.main(["--log", str(log), "--out", str(out), "--today", today])
    rows = {} if not out.exists() else {
        json.loads(x)["day"]: json.loads(x) for x in out.read_text().splitlines()}
    return rc, rows, out


def test_a_day_is_counted_by_group_device_source_and_referrer(tmp_path):
    rc, rows, _ = run(tmp_path)
    assert rc == 0
    r = rows["2026-12-11"]
    assert r["visitors"] == 2
    assert r["views"] == 6
    assert r["groups"] == {"/": 1, "/free-agents/me": 1, "/invite": 1, "/registration": 1,
                           "/team": 1, "/teams": 1}
    assert r["devices"] == {"phone": 1, "desktop": 1}
    assert r["sources"] == {"discord": 1, "other": 1}
    assert r["referrers"] == {"direct": 4, "search": 1}
    assert r["not_found"] == 1 and r["server_errors"] == 1
    assert r["bot_requests"] == 1


def test_anyone_who_opened_admin_is_dropped_for_the_whole_day(tmp_path):
    _, rows, _ = run(tmp_path)
    r = rows["2026-12-11"]
    assert r["staff_visitors"] == 1
    # The staff browser's /teams view is not among the counted ones.
    assert r["groups"]["/teams"] == 1


SCANNER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:120.0) Gecko/20100101 Firefox/120.0"


def test_only_a_served_staff_page_marks_a_visitor_as_staff():
    s = traffic.served_staff_page
    assert s("GET", "/admin", 200) and s("GET", "/admin/registration", 304)
    assert s("HEAD", "/admin/rosters", 200)
    assert s("POST", "/admin/registration/approve", 303)
    for method, path, status in [
            ("GET", "/admin/.env", 404),          # scanner, no such route
            ("GET", "/admin/phpinfo.php", 404),
            ("GET", "/admin", 303),               # signed out: sent to /login
            ("GET", "/admin/registration", 403),  # signed in, not staff
            ("GET", "/admin/.env", 301),          # nginx www -> apex
            ("POST", "/admin/.env", 301),
            ("POST", "/admin/registration/approve", 403),
            ("POST", "/admin/registration/approve", 401),
            ("GET", "/admin/registration", 499),
            ("GET", "/admin/registration", 500),
            ("GET", "/teams", 200),
            ("POST", "/register", 303)]:
        assert not s(method, path, status), (method, path, status)


def test_a_scanner_and_a_signed_out_visitor_on_admin_stay_ordinary_visitors(tmp_path):
    e, f = "203.0.113.50", "192.0.2.80"
    log = tmp_path / "site.access.log"
    log.write_text("".join([
        line("2026-12-13", "198.51.100.7", "/admin", ua=STAFF),
        line("2026-12-13", "198.51.100.7", "/admin/registration/approve", ua=STAFF,
             method="POST", status=303),
        line("2026-12-13", e, "/admin/.env", ua=SCANNER, status=404),
        line("2026-12-13", e, "/admin/phpinfo.php", ua=SCANNER, status=404),
        line("2026-12-13", e, "/", ua=SCANNER),
        line("2026-12-13", f, "/admin", ua=PHONE, status=303),
        line("2026-12-13", f, "/login", ua=PHONE),
        line("2026-12-13", f, "/teams", ua=PHONE),
    ]), encoding="utf-8")
    out = tmp_path / "o.jsonl"
    assert traffic.main(["--log", str(log), "--out", str(out), "--today", "2026-12-14"]) == 0
    r = json.loads(out.read_text().splitlines()[-1])
    assert r["staff_visitors"] == 1
    assert r["visitors"] == 2 and r["groups"] == {"/": 1, "/teams": 1}
    assert r["not_found"] == 2


def test_a_masked_invite_line_is_counted_under_invite(tmp_path):
    log = tmp_path / "site.access.log"
    log.write_text(line("2026-12-13", "192.0.2.9", "/invite/<redacted>", ua=PHONE)
                   + line("2026-12-13", "192.0.2.9", "/invite/<redacted>", ua=PHONE,
                          method="POST", status=303), encoding="utf-8")
    out = tmp_path / "o.jsonl"
    assert traffic.main(["--log", str(log), "--out", str(out), "--today", "2026-12-14"]) == 0
    r = json.loads(out.read_text().splitlines()[-1])
    assert r["groups"] == {"/invite": 1} and r["visitors"] == 1


def test_no_address_agent_token_or_query_reaches_the_file(tmp_path):
    _, rows, out = run(tmp_path)
    text = out.read_text()
    assert '"views"' in text
    assert not re.search(r"(\d{1,3}\.){3}\d{1,3}", text)
    for needle in (TOKEN, "Mozilla", "iPhone", "/12", "wp-login", "?"):
        assert needle not in text, needle


def test_today_is_not_written_and_older_rotations_are_read(tmp_path):
    _, rows, _ = run(tmp_path)
    assert "2026-12-12" not in rows
    assert rows["2026-12-10"]["groups"] == {"/rules": 1}
    assert rows["2026-12-09"]["groups"] == {"/venue": 1}


def test_a_stored_oldest_day_is_kept_and_newer_days_are_rewritten(tmp_path):
    out = tmp_path / "insights" / "daily.jsonl"
    out.parent.mkdir()
    stored = [{"day": "2026-12-01", "views": 99}, {"day": "2026-12-09", "views": 77},
              {"day": "2026-12-10", "views": 55}]
    out.write_text("".join(json.dumps(x) + "\n" for x in stored))
    _, rows, _ = run(tmp_path, out=out)
    assert rows["2026-12-01"]["views"] == 99   # gone from the logs: kept
    assert rows["2026-12-09"]["views"] == 77   # oldest logged day may be partial: kept
    assert rows["2026-12-10"]["views"] == 1    # recounted


def test_no_log_is_could_not_look(tmp_path):
    rc = traffic.main(["--log", str(tmp_path / "absent.log"), "--out", str(tmp_path / "o.jsonl")])
    assert rc == 2
    assert not (tmp_path / "o.jsonl").exists()


def test_a_log_in_another_format_is_a_finding_not_a_zero(tmp_path):
    log = tmp_path / "combined.log"
    log.write_text('203.0.113.9 - - [11/Dec/2026:12:00:00 -0500] "GET / HTTP/2.0" 200 5 "-" "x"\n')
    out = tmp_path / "o.jsonl"
    assert traffic.main(["--log", str(log), "--out", str(out)]) == 1
    assert not out.exists()


def test_page_groups_keep_only_the_first_segment():
    g = traffic.page_group
    assert g("/") == "/"
    assert g("/invite/abc/def") == "/invite"
    assert g("/reports/k1/duels/") == "/reports"
    assert g("/free-agents/me/") == "/free-agents/me"
    assert g("/2026/stats/") == "/2026"
    assert g("/Weird%20Path") == "other"
    for not_page in ("/admin", "/admin/x", "/api/home", "/auth/callback", "/steam/callback",
                     "/static/site.js", "/assets/a.png", "/gallery/3/img", "/schedule.ics",
                     "/health", "/login"):
        assert g(not_page) is None, not_page


def stale_listing(monkeypatch, gone, times):
    """log_files() answers with a file that no longer exists, `times` times."""
    real = traffic.log_files
    calls = {"n": 0}

    def listing(base):
        calls["n"] += 1
        files = real(base)
        return files + [gone] if calls["n"] <= times else files
    monkeypatch.setattr(traffic, "log_files", listing)
    return calls


def test_a_file_rotated_away_mid_read_is_re_listed(tmp_path, monkeypatch, capsys):
    calls = stale_listing(monkeypatch, str(tmp_path / "site.access.log.1"), times=1)
    rc, rows, _ = run(tmp_path)
    assert rc == 0 and calls["n"] == 2
    assert rows["2026-12-11"]["views"] == 6
    assert "WARNING" not in capsys.readouterr().out


def test_logs_that_keep_moving_skip_the_file_and_replace_no_stored_day(tmp_path, monkeypatch,
                                                                      capsys):
    out = tmp_path / "insights" / "daily.jsonl"
    out.parent.mkdir()
    out.write_text(json.dumps({"day": "2026-12-11", "views": 99}) + "\n")
    stale_listing(monkeypatch, str(tmp_path / "site.access.log.1"), times=traffic.READ_ATTEMPTS)
    rc, rows, _ = run(tmp_path, out=out)
    assert rc == 0
    assert "rotated away" in capsys.readouterr().out
    assert rows["2026-12-11"]["views"] == 99           # a short read never overwrites
    assert rows["2026-12-10"]["groups"] == {"/rules": 1}   # a new day is still added


def renamed_under_the_reader(monkeypatch, tmp_path, times):
    """Rotate as logrotate does (log.1 -> log.2, log -> log.1, new log) just after the
    live log was read and before log.1 is opened by name: no name vanishes."""
    log = tmp_path / "site.access.log"
    older = tmp_path / "site.access.log.2.gz"
    with gzip.open(older, "rt", encoding="utf-8") as fh:
        (tmp_path / "site.access.log.1").write_text(fh.read(), encoding="utf-8")
    older.unlink()
    real = traffic.read_lines
    calls = {"n": 0}

    def reader(path, seen):
        if path.endswith(".log.1") and calls["n"] < times:
            calls["n"] += 1
            (tmp_path / "site.access.log.1").replace(tmp_path / f"site.access.log.{calls['n'] + 1}")
            log.replace(tmp_path / "site.access.log.1")
            log.write_text("", encoding="utf-8")
        yield from real(path, seen)
    monkeypatch.setattr(traffic, "read_lines", reader)
    return log


def test_a_file_renamed_under_the_reader_is_not_counted_twice(tmp_path, monkeypatch):
    log = fixture(tmp_path)
    renamed_under_the_reader(monkeypatch, tmp_path, times=1)
    tally, skipped, failed = traffic.read_all(traffic.log_files(str(log)), skip_vanished=False)
    assert failed is None and not skipped
    assert tally.days()["2026-12-11"]["views"] == 6


def test_a_rotation_during_the_read_re_reads_everything(tmp_path, monkeypatch):
    log = fixture(tmp_path)
    renamed_under_the_reader(monkeypatch, tmp_path, times=1)
    out = tmp_path / "o.jsonl"
    assert traffic.main(["--log", str(log), "--out", str(out), "--today", "2026-12-12"]) == 0
    rows = {json.loads(x)["day"]: json.loads(x) for x in out.read_text().splitlines()}
    assert rows["2026-12-11"]["views"] == 6
    assert rows["2026-12-10"]["groups"] == {"/rules": 1}   # the file pushed to log.2 is read too


def test_logs_that_rotate_on_every_read_replace_no_stored_day(tmp_path, monkeypatch, capsys):
    log = fixture(tmp_path)
    renamed_under_the_reader(monkeypatch, tmp_path, times=traffic.READ_ATTEMPTS)
    out = tmp_path / "o.jsonl"
    out.write_text(json.dumps({"day": "2026-12-11", "views": 99}) + "\n")
    assert traffic.main(["--log", str(log), "--out", str(out), "--today", "2026-12-12"]) == 0
    rows = {json.loads(x)["day"]: json.loads(x) for x in out.read_text().splitlines()}
    assert rows["2026-12-11"]["views"] == 99
    assert "rotated during every read" in capsys.readouterr().out


def test_mid_compression_the_uncompressed_copy_is_read_once(tmp_path):
    log = fixture(tmp_path)
    older = (tmp_path / "site.access.log.2.gz")
    with gzip.open(older, "rt", encoding="utf-8") as fh:
        body = fh.read()
    (tmp_path / "site.access.log.2").write_text(body, encoding="utf-8")
    older.write_bytes(older.read_bytes()[:20])           # a .gz still being written
    out = tmp_path / "o.jsonl"
    assert traffic.main(["--log", str(log), "--out", str(out), "--today", "2026-12-12"]) == 0
    rows = {json.loads(x)["day"]: json.loads(x) for x in out.read_text().splitlines()}
    assert rows["2026-12-10"]["views"] == 1


def test_a_truncated_gz_that_stays_truncated_is_could_not_look(tmp_path):
    log = fixture(tmp_path)
    gz = tmp_path / "site.access.log.2.gz"
    gz.write_bytes(gz.read_bytes()[:20])
    out = tmp_path / "o.jsonl"
    assert traffic.main(["--log", str(log), "--out", str(out), "--today", "2026-12-12"]) == 2
    assert not out.exists()


def unit_directives(path):
    keys = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and line[0] not in "#;[" and "=" in line:
            k, _, v = line.partition("=")
            keys.setdefault(k.strip(), []).append(v.strip())
    return keys


def test_the_unit_has_systemd_create_the_directory_it_writes():
    # A ReadWritePaths= entry that does not exist fails the unit before the script runs.
    unit = unit_directives(ROOT / "scripts" / "systemd" / "ktp-lan-traffic.service")
    out_dir = pathlib.PurePosixPath(traffic.DEFAULT_OUT).parent
    assert unit["StateDirectory"] == [str(out_dir.relative_to("/var/lib"))]
    assert not any(str(out_dir) in v for v in unit.get("ReadWritePaths", []))


def test_a_failed_run_alerts():
    dropin = (ROOT / "scripts" / "systemd" / "dropins" / "ktp-lan-traffic.service.d"
              / "00-ktp-onfailure-alert.conf")
    assert unit_directives(dropin)["OnFailure"] == ["ktp-systemd-alert@%n.service"]
