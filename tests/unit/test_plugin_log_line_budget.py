"""Every log_amx call in a tracked plugin must fit the console log buffer.

KTPAMXX echoes each log_amx line through print_srvconsole, whose buffer is
384 bytes. A longer line is cut before its newline, so it runs into the next
line and the stats daemon parses the pair as one event (a KTPWitness init
line lost an hlstats_Events_Admin row that way).

Format strings are measured with each specifier at its widest plausible
expansion; a %s is assumed to be a player or flag name.
"""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

CONSOLE_BUFFER = 384
# vsnprintf is given sizeof - 1 and keeps one byte for the NUL.
CONSOLE_CHARS = CONSOLE_BUFFER - 2
TIMESTAMP = len("L 12/21/2026 - 10:58:00: ")
NEWLINE = 1

SPEC_RE = re.compile(r"%(?:\.(\d+))?([a-zA-Z])")
WIDEST = {"d": 11, "i": 11, "u": 10, "x": 8, "c": 1, "s": 31, "f": 16}
LOG_AMX_RE = re.compile(r'log_amx\(\s*"((?:[^"\\]|\\.)*)"')


def _plugins():
    out = subprocess.check_output(
        ["git", "ls-files", "*.sma"], cwd=ROOT, text=True)
    return [ROOT / p for p in out.split()]


def widest_render(fmt: str) -> int:
    fixed = len(SPEC_RE.sub("", fmt).encode("utf-8"))
    width = 0
    for precision, kind in SPEC_RE.findall(fmt):
        width += 12 if kind == "f" and precision else WIDEST.get(kind, 32)
    return fixed + width


def budget(plugin: Path) -> int:
    tag = f"[{plugin.stem}.amxx] "
    return CONSOLE_CHARS - TIMESTAMP - NEWLINE - len(tag)


def _calls():
    for plugin in _plugins():
        src = plugin.read_text(encoding="utf-8", errors="replace")
        for m in LOG_AMX_RE.finditer(src):
            line = src.count("\n", 0, m.start()) + 1
            yield plugin, line, m.group(1)


CALLS = list(_calls())


def test_the_scan_finds_plugins_and_calls():
    assert len(_plugins()) >= 5
    assert len(CALLS) >= 100


@pytest.mark.parametrize(
    "plugin,line,fmt", CALLS,
    ids=[f"{p.stem}:{n}" for p, n, _ in CALLS])
def test_log_amx_line_fits_the_console_buffer(plugin, line, fmt):
    worst = widest_render(fmt)
    assert worst <= budget(plugin), (
        f"{plugin.relative_to(ROOT)}:{line} can render {worst} chars, over "
        f"the {budget(plugin)} that fit before the newline is cut; shorten "
        f"it or split it across two log_amx calls")


def test_the_check_rejects_the_old_witness_init_line():
    old = ("[KTP-WITNESS] Initialized — observing match-flow + DODX forwards "
           "(controlpoints_init, client_spawn, client_changeteam, "
           "client_changeclass, client_death, client_damage, "
           "dod_grenade_explosion, client_score, dod_score_event, "
           "dod_stats_flush, dod_control_point_captured, "
           "dod_client_weapon_fire) + amx_witness_kill + "
           "amx_witness_dispatch_* rcons")
    assert widest_render(old) > budget(Path("KTPWitness.sma"))


def test_specifier_widths():
    assert widest_render("a=%d") == 2 + 11
    assert widest_render("n=%s t=%.2f") == len("n= t=") + 31 + 12
