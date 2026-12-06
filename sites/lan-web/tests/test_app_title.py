"""The app's title names the running edition rather than a fixed year."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _title(**env):
    run_env = {k: v for k, v in os.environ.items() if not k.startswith("LAN_EDITION")}
    run_env.update(env)
    r = subprocess.run([sys.executable, "-c", "from app.main import app; print(app.title)"],
                       cwd=ROOT, env=run_env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_title_follows_the_edition_key():
    assert _title(LAN_EDITION="denver-2027") == "WSDoD LAN Denver 2027"


def test_title_prefers_the_edition_name():
    assert _title(LAN_EDITION="denver-2027", LAN_EDITION_NAME="Mile High 2027") == \
        "WSDoD LAN Mile High 2027"
