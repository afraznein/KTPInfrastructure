import re
from pathlib import Path

from . import own_weapon_scenario as ow

BEGIN = "[OW] BEGIN a=3 aname=BotA b=5 bname=BotB wpn=kar"
LINE = '"BotB<5><BOT><Axis>" triggered "own_weapon_kill" against "BotA<3><BOT><Axis>" with "kar" (owner_drop "death") (since_drop_s "1.3")'


def body(*lines, mode="real"):
    return "\n".join([BEGIN, *lines, f"[OW] END mode={mode}"])


def test_real_pickup_and_one_line_is_ok():
    v = ow.judge(body("[OW] FWD id=5 wpn=6 value=0", "[OW] FWD id=5 wpn=10 value=1", LINE))
    assert v["status"] == "ok", v


def test_synthetic_pickup_is_not_exercised_even_with_the_right_line():
    v = ow.judge(body(LINE, mode="synthetic"))
    assert v["status"] == "not_exercised" and "no gun" in v["detail"]


def test_no_gun_and_no_line_is_not_exercised():
    assert ow.judge(body(mode="synthetic"))["status"] == "not_exercised"


def test_missing_line_is_a_pipeline_failure():
    v = ow.judge(body("[OW] FWD id=5 wpn=10 value=1"))
    assert v["status"] == "pipeline" and "saw 0" in v["detail"]


def test_a_gun_in_hand_with_no_pickup_report_is_a_pipeline_failure():
    for lines in ([], [LINE]):
        v = ow.judge(body(*lines, mode="unreported"))
        assert v["status"] == "pipeline" and "never reported the pickup" in v["detail"], v


def test_two_lines_is_a_pipeline_failure():
    assert ow.judge(body(LINE, LINE))["status"] == "pipeline"


def test_wrong_owner_is_a_pipeline_failure():
    v = ow.judge(body(LINE.replace('against "BotA', 'against "BotC')))
    assert v["status"] == "pipeline" and "expected BotB -> BotA with kar" in v["detail"]


def test_abort_is_not_exercised():
    v = ow.judge("[OW] ABORT need two live teammates carrying different primaries\n")
    assert v["status"] == "not_exercised" and "teammates" in v["detail"]


def test_incomplete_window_is_a_pipeline_failure():
    assert ow.judge(BEGIN)["status"] == "pipeline"


OLDER = "[OW] OLDER c=7 cname=BotC at 1038 -425 -500"


def pickup(from_death, from_older):
    return f"[OW] FWD id=5 wpn=10 value=1 from_death={from_death} from_older={from_older}"


def test_a_missing_line_beside_a_nearer_older_gun_names_the_cause():
    v = ow.judge(body(OLDER, pickup(410, 12)))
    assert v["status"] == "pipeline" and "saw 0" in v["detail"], v
    assert "BotC's older kar was dropped 12 units from the pickup, BotA's 410" in v["detail"], v
    assert "went by position" in v["detail"], v


def test_a_missing_line_with_no_nearer_gun_blames_nothing():
    for lines in ([OLDER, pickup(12, 410)], ["[OW] FWD id=5 wpn=10 value=1 from_death=79"]):
        v = ow.judge(body(*lines))
        assert v["status"] == "pipeline" and v["detail"] == "expected one own_weapon_kill line from BotB, saw 0", v


def test_ok_says_whether_the_older_gun_was_tested():
    assert "proved against an older gun" in ow.judge(body(OLDER, pickup(410, 12), LINE))["detail"]
    for lines in ([OLDER, pickup(12, 410)], [OLDER, "[OW] OLDER off nobody stands far enough from the spot",
                  "[OW] FWD id=5 wpn=10 value=1 from_death=79"]):
        v = ow.judge(body(*lines, LINE))
        assert v["status"] == "ok" and "older gun not tested" in v["detail"], v


def test_another_players_real_own_weapon_kill_is_not_counted():
    other = LINE.replace("BotB<5>", "BotX<9>").replace("BotA<3>", "BotY<8>")
    assert ow.judge(body(pickup(410, 12), other, LINE))["status"] == "ok"
    assert "saw 0" in ow.judge(body(pickup(410, 12), other))["detail"]


def test_crediting_the_older_guns_owner_is_a_pipeline_failure():
    v = ow.judge(body(OLDER, pickup(410, 12), LINE.replace("BotA<3>", "BotC<7>")))
    assert v["status"] == "pipeline" and "names BotB -> BotC" in v["detail"], v


def test_a_skipped_teammate_abort_is_not_exercised():
    v = ow.judge("[OW] ABORT need two live teammates carrying different primaries, A on its spawn loadout (2 skipped)\n")
    assert v["status"] == "not_exercised" and "spawn loadout" in v["detail"]


# A Lane B run's own lines: the drive wrote to a removed gun while clearing the older one.
CRASH = """L 12/27/2026 - 21:06:32: [ReAPI] set_entvar: invalid or uninitialized entity
L 12/27/2026 - 21:06:32: [AMXX] Run time error 10 (plugin "KTPAssistDrive.amxx") (native "set_entvar") - debug not enabled!"""


def test_a_run_time_error_is_named_and_wins_over_the_watchdogs_abort():
    for tail in ("", "\n[OW] ABORT the drive did not finish in 18 s"):
        v = ow.judge(f"{BEGIN}\n{OLDER}\n{CRASH}{tail}")
        assert v["status"] == "pipeline", v
        assert v["detail"] == ("KTPAssistDrive stopped on run time error 10 in set_entvar "
                               "(set_entvar: invalid or uninitialized entity)")


def test_another_plugins_run_time_error_is_not_ours():
    assert ow.judge(body(LINE, CRASH.replace("KTPAssistDrive", "stats_logging")))["status"] == "ok"


class Clock:
    """Time that only passes when the scenario sleeps."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def run_with(log, tmp_path, monkeypatch):
    path = tmp_path / "server.log"
    path.write_text("boot\n")

    class Handle:
        def rcon(self, _command):
            path.write_text("boot\n" + log)

    monkeypatch.setattr(ow, "time", Clock())
    return ow.run(Handle(), path)


def test_run_says_what_stopped_the_drive(tmp_path, monkeypatch):
    assert "run time error 10 in set_entvar" in run_with(f"{BEGIN}\n{CRASH}\n", tmp_path, monkeypatch)["detail"]


def test_run_without_an_error_still_reports_the_timeout(tmp_path, monkeypatch):
    assert run_with(f"{BEGIN}\n", tmp_path, monkeypatch)["detail"] == "no [OW] END within 30 s"


def test_a_run_with_the_line_removed_fails_the_lane(tmp_path, monkeypatch):
    log = body(OLDER, pickup(410, 12) + " a_gun=1", LINE) + "\n"
    assert run_with(log, tmp_path, monkeypatch)["status"] == "ok"
    v = run_with(log.replace(LINE + "\n", ""), tmp_path, monkeypatch)
    assert v["status"] == "pipeline" and "saw 0" in v["detail"], v


def shield(state, at, name="BotB", slot=5):
    return f"L 12/27/2026 - 21:06:31: [KTPAssistDrive.amxx] [OW] SHIELD {state} id={slot} name={name} t={at:.3f}\n"


def test_shield_windows_pair_each_bot():
    log = shield("on", 100) + shield("on", 100, "BotA", 3) + shield("off", 101, "BotA", 3) + shield("off", 109.5)
    assert ow.shield_windows(log) == [("BotA", 100.0, 101.0), ("BotB", 100.0, 109.5)]


def test_a_shield_with_no_known_end_covers_nothing():
    assert ow.shield_windows(shield("on", 100)) == []
    assert ow.shield_windows(shield("on", 100) + shield("off", 100 + ow.MAX_SHIELD_SECONDS + 1)) == []
    assert ow.shield_windows(shield("on", 100) + shield("off", 105, "SomeoneElse")) == []
    assert ow.shield_windows(shield("off", 105)) == []


DRIVE = (Path(__file__).parent / "diagnostics" / "KTPAssistDrive.sma").read_text(encoding="utf-8")


def functions(prefix):
    return re.findall(r"^(?:stock |public )(?:bool:)?(" + prefix + r"\w*)\([^\n]*\) \{\n(.*?)^\}", DRIVE, re.M | re.S)


def test_the_drive_checks_an_entity_before_every_write():
    writers = [(name, text) for name, text in functions("(?:ow_|cmd_own)") if "set_entvar(" in text]
    assert {name for name, _ in writers} >= {"ow_remove_box", "ow_move_box", "ow_put_still", "ow_shield", "cmd_own_weapon"}
    for name, text in writers:
        for write in re.finditer(r"\bset_entvar\((\w+),", text):
            assert f"ow_writable({write.group(1)})" in text[:write.start()], f"{name} writes to {write.group(1)} unchecked"


def test_a_gun_is_known_by_its_entity_before_its_owner_dies():
    code = dict(functions("(?:ow_|cmd_own)"))
    a, c = code["ow_kill_a"], code["cmd_own_weapon"]
    assert a.index("g_owGunA = ow_held_gun(g_owA, g_owWpn)") < a.index("user_kill(g_owA)")
    assert c.index("g_owGunC = ow_held_gun(g_owC, g_owWpn)") < c.index("user_kill(g_owC)")
    for step in ("ow_drop", "ow_put_b_on_gun", "ow_poll"):
        assert "ow_box_with(g_owGunA)" in code[step], step


def test_only_as_own_gun_in_bs_hands_counts_as_the_pickup():
    forward = dict(functions("dod_client_weaponpickup"))["dod_client_weaponpickup"]
    assert re.search(r"if \(value && weapon == g_owWpn && ow_b_has_a_gun\(\)\)\s+g_owPicked = true", forward)
    assert DRIVE.count("g_owPicked = true") == 1


def test_b_finds_no_other_gun_before_or_after_its_drop():
    code = dict(functions("ow_"))
    drop = code["ow_press_drop"]
    assert drop.index("ow_clear_guns(at)") < drop.index('amxclient_cmd(g_owB, "drop", cls)') < drop.rindex("ow_clear_guns(at)")
    assert "ow_clear_guns(o)" in code["ow_drop"]
    assert "e == keep" in code["ow_clear_guns"] and "keep = ow_box_with(g_owGunA)" in code["ow_clear_guns"]
    for step in ("ow_touch", "ow_poll"):
        assert code[step].index("ow_redrop()") < code[step].index("ow_put_b_on_gun()"), step


def test_the_watchdog_is_armed_before_the_first_shield_and_ends_in_time():
    code = dict(functions("(?:ow_|cmd_own)"))
    start = code["cmd_own_weapon"]
    assert start.index('set_task(OW_WATCHDOG, "ow_watchdog", 77303)') < start.index("ow_shield(")
    dog = code["ow_watchdog"]
    assert dog.index("remove_task(77302)") < dog.index("ow_end_window()") < dog.index("[OW] ABORT")
    seconds = float(re.search(r"#define OW_WATCHDOG ([\d.]+)", DRIVE).group(1))
    redrops = int(re.search(r"#define OW_MAX_REDROPS (\d+)", DRIVE).group(1))
    longest = 1.0 + 0.3 + 0.5 * (1 + redrops) + 0.25 * 32
    assert longest + 3 < seconds < ow.MAX_SHIELD_SECONDS < 30
