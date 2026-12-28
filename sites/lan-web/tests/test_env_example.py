"""Every environment variable the app and its tools read is in .env.example, and
the file loads as it stands: a listed-but-empty number would stop the app."""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
READ = re.compile(r"""(?:getenv|environ\.get)\(\s*["']([A-Z][A-Z0-9_]+)["']""")
LISTED = re.compile(r"^#?([A-Z][A-Z0-9_]+)=(.*)$", re.M)


def test_every_variable_the_app_reads_is_listed():
    read = {name for d in ("app", "tools") for p in (ROOT / d).rglob("*.py")
            for name in READ.findall(p.read_text(encoding="utf-8"))}
    listed = {name for name, _ in LISTED.findall((ROOT / ".env.example").read_text(encoding="utf-8"))}
    assert len(read) > 40 and read <= listed, sorted(read - listed)


def test_the_example_loads_as_it_is():
    env = dict(os.environ)
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        m = re.match(r"([A-Z][A-Z0-9_]+)=(.*)$", line)
        if m:
            env[m[1]] = m[2].split(" #", 1)[0].strip()
    r = subprocess.run([sys.executable, "-c", "from app.config import settings as s; "
                        "print(s.site_mount, s.photo_thumb_px, s.seats)"],
                       cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert r.stdout.split() == ["/2026", "480", "90"], r.stderr[-500:]
