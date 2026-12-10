"""Every tracked /etc/cron.d source ends in a newline.

Debian/Ubuntu cron refuses a cron.d file whose last line has no newline: it logs
"Missing newline before EOF, this crontab file will be ignored" once, at load, and
then never runs anything in it. Nothing else reports it, so the job just stops.

The data server's ktp-backup-watchdog file was in that state, which is how the
backup watchdog went silent while every other cron.d job kept running.

Only scripts/cron.d is checked. ops/cron-inventory holds verbatim captures of the
boxes, and a capture of a broken file has to be able to say so.
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CRON_D = ROOT / "scripts" / "cron.d"
SOURCES = sorted(p for p in CRON_D.iterdir() if p.is_file())


def _ends_in_newline(data: bytes) -> bool:
    return data.endswith(b"\n")


def test_there_are_sources_to_check():
    assert "ktp-backup-watchdog" in {p.name for p in SOURCES}
    assert len(SOURCES) > 1


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_cron_d_source_ends_in_newline(path):
    data = path.read_bytes()
    assert data, f"{path.name} is empty"
    assert _ends_in_newline(data), (
        f"{path.name} has no final newline; cron will ignore the whole file")


def test_the_check_can_fail():
    live = (CRON_D / "ktp-backup-watchdog").read_bytes()
    assert _ends_in_newline(live)
    assert not _ends_in_newline(live.rstrip(b"\n"))


def test_watchdog_source_runs_the_installed_script():
    text = (CRON_D / "ktp-backup-watchdog").read_text(encoding="utf-8")
    jobs = [l for l in text.splitlines() if l.strip() and not l.startswith("#")]
    assert len(jobs) == 1
    fields = jobs[0].split()
    assert fields[5] == "root"
    assert fields[6] == "/usr/local/bin/ktp-backup-watchdog.sh"
