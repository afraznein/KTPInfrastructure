import hashlib

from . import door_hold_scenario as scenario

_T = "L 11/18/2026 - 20:10:00: "
_DRIVE = _T + "[KTPAssistDrive.amxx] "


def _push(blocked_ms, guard=0):
    return (f"{_T}[KTP_PROFILE] push: blocked=1 rotate=1 move=0 episodes=1 pushers=1 "
            f"untracked=0 client_blocks=1 victims=1 blocked_ms={blocked_ms:.1f} "
            f"guard={guard} guard_skip=0\n")


def _sample(door_yaw=-43.0, bot=(-96.9, -944.0, -76.0), bot_yaw=180.0):
    return (f"{_DRIVE}[DD] SAMPLE door_yaw={door_yaw:.2f} door_avel=100.0 "
            f"bot={bot[0]:.1f} {bot[1]:.1f} {bot[2]:.1f} bot_yaw={bot_yaw:.1f}\n")


def _drive(push_lines, *, bot_yaw=180.0, bot=(-96.9, -944.0, -76.0), door_yaw=-43.0):
    body = (f"{_DRIVE}[DD] BEGIN userid=3 door=180 yaw={bot_yaw:.1f}\n"
            f"{_DRIVE}[DD] OPENED door_yaw=-90.0\n"
            f"{_DRIVE}[DD] PLACED yaw={bot_yaw:.1f}\n")
    for line in push_lines:
        body += _sample(door_yaw, bot, bot_yaw) + line
    return body + _sample(door_yaw, bot, bot_yaw) + f"{_DRIVE}[DD] END\n"


def _judge(body, expect, yaw=180.0, pre="L 11/18/2026 - 20:09:59: earlier\n" + _push(4999.0)):
    # The pre-window push: line is a held interval from an earlier leg; it must not count.
    text = pre + body
    return scenario.judge_leg(text, len(pre.splitlines()), leg="t", yaw=yaw,
                              expect=expect, interval_s=5.0)


def test_a_held_interval_reproduces_the_hold():
    result = _judge(_drive([_push(1200.0), _push(4990.0), _push(5000.0)]), "held")
    assert result["status"] == "ok", result
    assert result["max_blocked_ms"] == 5000.0


def test_no_hold_with_the_guard_off_is_a_failed_reproduction():
    result = _judge(_drive([_push(2.1), _push(0.0)]), "held")
    assert result["status"] == "pipeline"
    assert "reproduction failed" in result["detail"]


def test_a_released_door_passes_the_control():
    result = _judge(_drive([_push(2.1), _push(4.2)], bot_yaw=0.0, door_yaw=-89.0),
                    "released", yaw=0.0)
    assert result["status"] == "ok", result


def test_a_door_still_pressing_fails_the_control():
    result = _judge(_drive([_push(4.2), _push(3100.0)], bot_yaw=0.0), "released", yaw=0.0)
    assert result["status"] == "pipeline"


def test_the_guard_leg_needs_a_counted_retarget():
    ok = _judge(_drive([_push(2.1, guard=1), _push(0.0)]), "guarded")
    assert ok["status"] == "ok", ok
    assert ok["guard"] == 1
    # Released without a re-target: the game reversed it, so the guard was never tested.
    silent = _judge(_drive([_push(2.1), _push(0.0)]), "guarded")
    assert silent["status"] == "pipeline"
    assert "guard= counted nothing" in silent["detail"]
    held = _judge(_drive([_push(5000.0, guard=0)]), "guarded")
    assert held["status"] == "pipeline"


def test_setup_failures_are_not_exercised():
    abort = _judge(f"{_DRIVE}[DD] ABORT door not found at the thunder2 hinge\n", "held")
    assert abort["status"] == "not_exercised"
    assert "door not found" in abort["detail"]

    walked = _judge(_drive([_push(5000.0)], bot=(-200.0, -700.0, -76.0)), "held")
    assert walked["status"] == "not_exercised"
    assert "moved" in walked["detail"]

    # 150 at this spot points across the hinge line, so the game would read the other side.
    turned = _judge(_drive([_push(5000.0)], bot_yaw=150.0), "held", yaw=180.0)
    assert turned["status"] == "not_exercised"
    assert "other side of the hinge line" in turned["detail"]

    no_push = _judge(_drive([]), "held")
    assert no_push["status"] == "not_exercised"
    assert "no push:" in no_push["detail"]


def test_facing_is_judged_on_the_side_the_game_reads_not_the_exact_yaw():
    # The AI turned the bot south (the 11-30 run logged -90..-111); DoorGoUp reads the same side
    # as 180, so the hold is still the modelled one.
    south = _judge(_drive([_push(5000.0)], bot_yaw=-111.5), "held", yaw=180.0)
    assert south["status"] == "ok", south
    # The same south facing is the WRONG side for the release control.
    release = _judge(_drive([_push(2.1)], bot_yaw=-103.0), "released", yaw=0.0)
    assert release["status"] == "not_exercised"
    assert "other side of the hinge line" in release["detail"]
    # Facing along the hinge-to-bot line could read either way.
    along = scenario.facing_side((-111.0, -964.0), -47.0)
    assert along == 0


def test_facing_side_matches_the_design_notes_two_cases():
    placed = (-111.0, -964.0)
    assert scenario.facing_side(placed, scenario.HOLD_YAW) == -1
    assert scenario.facing_side(placed, scenario.RELEASE_YAW) == 1
    assert scenario.facing_side(placed, -180.0) == scenario.facing_side(placed, 180.0)


def test_yaw_drift_wraps_around_180():
    # -180 and 180 are the same facing; the drive may log either.
    result = _judge(_drive([_push(5000.0)], bot_yaw=-179.6), "held", yaw=180.0)
    assert result["status"] == "ok", result


def test_an_incomplete_drive_is_a_pipeline_failure():
    body = f"{_DRIVE}[DD] BEGIN userid=3 door=180 yaw=180.0\n{_DRIVE}[DD] OPENED door_yaw=-90.0\n"
    assert _judge(body, "held")["status"] == "pipeline"


def test_summary_takes_the_worst_leg():
    ok = {"leg": "a", "status": "ok", "detail": ""}
    gap = {"leg": "b", "status": "not_exercised", "detail": ""}
    bad = {"leg": "c", "status": "pipeline", "detail": ""}
    assert scenario.summarize([ok, ok])["status"] == "ok"
    assert scenario.summarize([ok, gap])["status"] == "not_exercised"
    assert scenario.summarize([gap, bad, ok])["status"] == "pipeline"
    assert scenario.summarize([ok, gap])["code"] == scenario.CODE


class _Handle:
    """Answers the harness's rcons the way the server would, and writes the drive's log."""

    def __init__(self, log, *, guard=None, refuse=False, legs=(), live_after=1,
                 hold_bot=7, doors=None):
        self.log = log
        self.hold_bot = hold_bot
        # States ktp_dd_close reports, in order; the last one repeats. Default: closed.
        self.doors = list(doors or ["closed"])
        self.guard = guard
        self.refuse = refuse
        self.legs = list(legs)
        self.sent = []
        # How many ktp_dd_live polls after addbot before the bot is alive; None = never.
        self.live_after = live_after
        self.live_polls = 0

    def rcon(self, command):
        self.sent.append(command)
        name = scenario.GUARD_CVAR
        if command == name:
            if self.guard is None:
                return f'Unknown command "{name}"\n'
            return f'"{name}" is "{self.guard}"\n'
        if command.startswith(name + " "):
            value = command.split()[1]
            self.guard = "0" if self.refuse else value
            return ""
        if command == "ktp_dd_live":
            if "addbot allies" not in self.sent:
                return "[DD] LIVE n=0\n"
            self.live_polls += 1
            alive = self.live_after is not None and self.live_polls >= self.live_after
            return f"[DD] LIVE n={1 if alive else 0}\n"
        if command == "ktp_dd_hold":
            return f"[DD] HOLD bot={self.hold_bot} held=11 near=0\n"
        if command == "ktp_dd_close":
            state = self.doors.pop(0) if len(self.doors) > 1 else self.doors[0]
            yaw = "0.0" if state == "closed" else "90.0"
            return f"[DD] DOOR state={state} door_yaw={yaw} door_avel=0.0 near=0\n"
        if command == "ktp_dd_free":
            return "[DD] FREE\n"
        if command == "status":
            return "hostname: lane-b\nmap     :  dod_thunder2 at: 0 x, 0 y, 0 z\n"
        if command.startswith("ktp_dd_run"):
            with self.log.open("a", encoding="utf-8") as stream:
                stream.write(self.legs.pop(0))
        return ""

    def wait_ready(self, *, timeout, poll_interval):
        return None


def _serverfiles(tmp_path, content=b"thunder2"):
    maps = tmp_path / "hlds" / "dod" / "maps"
    maps.mkdir(parents=True)
    (maps / "dod_thunder2.bsp").write_bytes(content)
    return tmp_path / "hlds"


def _run(tmp_path, monkeypatch, handle, *, engine_lane=True, content=b"thunder2"):
    monkeypatch.setattr(scenario.time, "sleep", lambda _: None)
    monkeypatch.setattr(scenario, "MAP_MD5", hashlib.md5(b"thunder2").hexdigest())
    serverfiles = _serverfiles(tmp_path, content)
    return scenario.run(handle, handle.log, serverfiles=serverfiles,
                        engine_lane=engine_lane, interval_s=5.0)


def _log(tmp_path):
    log = tmp_path / "game.log"
    log.write_text("L 11/18/2026 - 20:00:00: boot\n", encoding="utf-8")
    return log


_HOLD = _drive([_push(5000.0)])
_RELEASE = _drive([_push(2.1)], bot_yaw=0.0)
_GUARDED = _drive([_push(2.1, guard=1)])


def test_all_three_legs_pass_on_a_guard_engine(tmp_path, monkeypatch):
    handle = _Handle(_log(tmp_path), guard="0", legs=[_HOLD, _RELEASE, _GUARDED])
    result = _run(tmp_path, monkeypatch, handle)
    assert result["status"] == "ok", result
    assert [leg["leg"] for leg in result["legs"]] == ["hold", "release", "guard"]
    assert "changelevel dod_thunder2" in handle.sent
    # The guard is left off and the roster freed for whatever runs after.
    assert handle.sent[-2:] == [f"{scenario.GUARD_CVAR} 0", "ktp_dd_free"]
    assert result["hold"]["bot_userid"] == 7
    assert "roster: drive bot userid 7" in result["detail"]
    # The frag-marker check stops reading where the scenario's own map begins.
    assert result["log_line_offset"] == 1
    # Every leg starts from a door that read closed.
    assert all(leg["door_before"]["state"] == "closed" for leg in result["legs"])


def test_the_roster_is_held_before_the_first_drive(tmp_path, monkeypatch):
    handle = _Handle(_log(tmp_path), guard="0", legs=[_HOLD, _RELEASE, _GUARDED])
    _run(tmp_path, monkeypatch, handle)
    sent = handle.sent
    first_drive = next(i for i, c in enumerate(sent) if c.startswith("ktp_dd_run"))
    assert sent.index("addbot allies") < sent.index("ktp_dd_hold") < first_drive
    assert sent.index("ktp_dd_close") < first_drive


def test_no_bot_to_hold_is_not_exercised_and_never_drives(tmp_path, monkeypatch):
    handle = _Handle(_log(tmp_path), guard="0", hold_bot=0)
    result = _run(tmp_path, monkeypatch, handle)
    assert result["status"] == "not_exercised"
    assert "ktp_dd_hold" in result["detail"]
    assert not any(c.startswith("ktp_dd_run") for c in handle.sent)


def test_a_door_that_never_closes_skips_the_leg_and_says_why(tmp_path, monkeypatch):
    handle = _Handle(_log(tmp_path), guard="0", doors=["prompted"])
    result = _run(tmp_path, monkeypatch, handle)
    assert result["status"] == "not_exercised"
    assert [leg["status"] for leg in result["legs"]] == ["not_exercised"] * 3
    assert "did not read closed" in result["legs"][0]["detail"]
    assert "door_yaw" in result["legs"][0]["detail"]
    assert not any(c.startswith("ktp_dd_run") for c in handle.sent)
    # The guard is still switched back off and the roster still freed.
    assert handle.sent[-2:] == [f"{scenario.GUARD_CVAR} 0", "ktp_dd_free"]


def test_the_door_must_read_closed_twice_running(tmp_path, monkeypatch):
    doors = ["prompted", "closed", "moving", "closed", "closed"]
    handle = _Handle(_log(tmp_path), guard="0", legs=[_HOLD, _RELEASE, _GUARDED], doors=doors)
    result = _run(tmp_path, monkeypatch, handle)
    assert result["status"] == "ok", result
    first_drive = next(i for i, c in enumerate(handle.sent) if c.startswith("ktp_dd_run"))
    assert handle.sent[:first_drive].count("ktp_dd_close") == 5


def test_an_engine_without_the_cvar_still_reproduces_but_cannot_prove(tmp_path, monkeypatch):
    handle = _Handle(_log(tmp_path), guard=None, legs=[_HOLD, _RELEASE])
    result = _run(tmp_path, monkeypatch, handle)
    assert result["status"] == "not_exercised"
    assert result["legs"][0]["status"] == "ok"
    assert "has no ktp_door_reversal_guard" in result["legs"][2]["detail"]
    assert not any(c.startswith(scenario.GUARD_CVAR + " ") for c in handle.sent)


def test_a_refused_guard_is_not_exercised(tmp_path, monkeypatch):
    handle = _Handle(_log(tmp_path), guard="0", refuse=True, legs=[_HOLD, _RELEASE])
    result = _run(tmp_path, monkeypatch, handle)
    assert result["status"] == "not_exercised"
    assert "not the build" in result["legs"][2]["detail"]


def test_missing_preconditions_never_touch_the_server(tmp_path, monkeypatch):
    handle = _Handle(_log(tmp_path), guard="0")
    result = _run(tmp_path, monkeypatch, handle, engine_lane=False)
    assert result["status"] == "not_exercised"
    assert "engine lane" in result["detail"]
    assert handle.sent == []
    assert "log_line_offset" not in result


def test_a_missing_or_different_map_is_not_exercised(tmp_path, monkeypatch):
    monkeypatch.setattr(scenario.time, "sleep", lambda _: None)
    handle = _Handle(_log(tmp_path), guard="0")
    result = scenario.run(handle, handle.log, serverfiles=tmp_path / "empty",
                          engine_lane=True, interval_s=5.0)
    assert result["status"] == "not_exercised"
    assert "not in the Lane B image" in result["detail"]

    other = _run(tmp_path, monkeypatch, handle, content=b"another build")
    assert other["status"] == "not_exercised"
    assert "measured on" in other["detail"]
    assert handle.sent == []


def test_the_bot_is_added_after_the_changelevel_and_before_the_drive(tmp_path, monkeypatch):
    handle = _Handle(_log(tmp_path), guard="0", legs=[_HOLD, _RELEASE, _GUARDED], live_after=3)
    result = _run(tmp_path, monkeypatch, handle)
    assert result["status"] == "ok", result
    sent = handle.sent
    change = sent.index("changelevel dod_thunder2")
    add = sent.index("addbot allies")
    first_drive = next(i for i, c in enumerate(sent) if c.startswith("ktp_dd_run"))
    assert change < sent.index("balance teams off") < add < first_drive
    assert sent.count("addbot allies") == 1
    assert handle.live_polls == 3


def test_a_bot_that_never_spawns_is_not_exercised_and_the_drive_never_runs(tmp_path, monkeypatch):
    handle = _Handle(_log(tmp_path), guard="0", live_after=None)
    result = _run(tmp_path, monkeypatch, handle)
    assert result["status"] == "not_exercised"
    assert "no live player" in result["detail"]
    assert not any(c.startswith("ktp_dd_run") for c in handle.sent)
    assert handle.live_polls == scenario.BOT_SPAWN_POLLS


def test_the_drive_registers_the_live_probe_the_scenario_polls():
    from pathlib import Path
    sma = (Path(scenario.__file__).parent / "diagnostics/KTPAssistDrive.sma").read_text(encoding="utf-8")
    assert 'register_srvcmd("ktp_dd_live", "cmd_door_live")' in sma
    assert 'server_print("[DD] LIVE n=%d", num)' in sma
    for command, handler in (("ktp_dd_hold", "cmd_door_hold"), ("ktp_dd_close", "cmd_door_close"),
                             ("ktp_dd_free", "cmd_door_free")):
        assert f'register_srvcmd("{command}", "{handler}")' in sma
    assert '"[DD] HOLD bot=%d held=%d near=%d"' in sma
    assert '"[DD] DOOR state=%s door_yaw=%.1f door_avel=%.1f near=%d"' in sma


def test_the_drive_keeps_its_bot_alive_and_pinned():
    from pathlib import Path
    sma = (Path(scenario.__file__).parent / "diagnostics/KTPAssistDrive.sma").read_text(encoding="utf-8")
    place = sma.split("public dd_place()", 1)[1].split("public dd_sample()", 1)[0]
    assert "dd_set(g_ddBot, FL_GODMODE | FL_FROZEN)" in place
    hold = sma.split("public dd_hold()", 1)[1].split("stock bool:dd_hold_start()", 1)[0]
    assert "dd_set(id, FL_GODMODE | FL_FROZEN)" in hold
    # The door is closed through its own return, never by writing its angles.
    close = sma.split("public cmd_door_close()", 1)[1].split("public cmd_door()", 1)[0]
    assert "var_nextthink" in close and "var_angles" not in close


_WRONG_SIDE = _drive([_push(5000.0)], bot_yaw=102.3)


def test_one_bot_drives_every_leg(tmp_path, monkeypatch):
    # Switching drivers between legs left two bots parked on one spot, and the door would not
    # close past them (run 50152299576).
    handle = _Handle(_log(tmp_path), guard="0", legs=[_HOLD, _RELEASE, _GUARDED])
    _run(tmp_path, monkeypatch, handle)
    drives = [c for c in handle.sent if c.startswith("ktp_dd_run")]
    assert drives == ["ktp_dd_run 180", "ktp_dd_run 0", "ktp_dd_run 180"]


def test_a_leg_the_ai_turned_is_driven_once_more(tmp_path, monkeypatch):
    handle = _Handle(_log(tmp_path), guard="0", legs=[_WRONG_SIDE, _HOLD, _RELEASE, _GUARDED])
    result = _run(tmp_path, monkeypatch, handle)
    assert result["status"] == "ok", result
    assert [leg["attempts"] for leg in result["legs"]] == [2, 1, 1]
    assert sum(c.startswith("ktp_dd_run") for c in handle.sent) == 4


def test_the_retry_is_capped_and_reports_the_last_attempt(tmp_path, monkeypatch):
    legs = [_WRONG_SIDE] * scenario.LEG_ATTEMPTS + [_RELEASE, _GUARDED]
    handle = _Handle(_log(tmp_path), guard="0", legs=legs)
    result = _run(tmp_path, monkeypatch, handle)
    hold = result["legs"][0]
    assert hold["status"] == "not_exercised" and hold["attempts"] == scenario.LEG_ATTEMPTS
    assert "other side of the hinge line" in hold["detail"]


def test_a_failed_reproduction_or_an_abort_is_not_retried(tmp_path, monkeypatch):
    no_hold = _drive([_push(2.1)])
    aborted = f"{_DRIVE}[DD] ABORT the bot died or left\n"
    handle = _Handle(_log(tmp_path), guard="0", legs=[no_hold, aborted, _GUARDED])
    result = _run(tmp_path, monkeypatch, handle)
    assert [leg["attempts"] for leg in result["legs"]] == [1, 1, 1]
    assert result["legs"][0]["status"] == "pipeline"


def test_the_drive_bot_is_frozen_except_while_it_walks_into_the_door():
    from pathlib import Path
    sma = (Path(scenario.__file__).parent / "diagnostics/KTPAssistDrive.sma").read_text(encoding="utf-8")
    release = sma.split("stock dd_release(", 1)[1].split("\n}\n", 1)[0]
    # Released, it is parked frozen; left to roam it walked into the arc and blocked the
    # guard leg's opening swing (run 50145989452).
    assert "dd_set(g_ddBot, FL_GODMODE | FL_FROZEN)" in release
    assert "dd_clear(g_ddBot, FL_FROZEN)" not in release
    door = sma.split("public cmd_door()", 1)[1].split("public dd_place()", 1)[0]
    assert door.index("g_ddWalking = true") < door.index("dd_put(g_ddBot, DD_OPENER)")
    place = sma.split("public dd_place()", 1)[1].split("public dd_sample()", 1)[0]
    assert place.lstrip("{\n\t ").startswith("g_ddWalking = false")


def _drive_source() -> str:
    from pathlib import Path
    return (Path(scenario.__file__).parent / "diagnostics/KTPAssistDrive.sma").read_text(
        encoding="utf-8")


def test_the_drive_pins_the_facing_inside_the_bots_move():
    # new_bot turns its bot toward the next waypoint before each move, so a yaw written once
    # from a task lasted a frame; release passed in 1 of 5 runs on that coin flip.
    sma = _drive_source()
    assert 'RegisterHookChain(RH_SV_AllowPhysent, "dd_pin_facing")' in sma
    pin = sma.split("public dd_pin_facing(", 1)[1].split("\n}\n", 1)[0]
    assert "if (client != g_ddBot)" in pin and "dd_face(client, g_ddPinYaw)" in pin
    door = sma.split("public cmd_door()", 1)[1].split("public dd_place()", 1)[0]
    assert "dd_pin_on(DD_OPEN_YAW)" in door
    place = sma.split("public dd_place()", 1)[1].split("public dd_sample()", 1)[0]
    assert place.index('log_amx("[DD] OPENED') < place.index("g_ddPinYaw = g_ddYaw") \
        < place.index('log_amx("[DD] PLACED')


def test_the_walk_stops_when_the_leaf_moves_without_writing_origin_inside_the_move():
    # A bot left walking blocked the opening swing itself and the door stayed near closed
    # (release leg, run 50158290012, aborted at door yaw -10.1).
    pin = _drive_source().split("public dd_pin_facing(", 1)[1].split("\n}\n", 1)[0]
    assert "g_ddWalking = false" in pin and "dd_set(client, FL_GODMODE | FL_FROZEN)" in pin
    # The move in progress copies its own origin and velocity back over anything set here.
    assert "dd_put(" not in pin and "var_velocity" not in pin and "set_user_origin" not in pin


def test_every_way_out_of_a_drive_turns_the_pin_off():
    sma = _drive_source()
    release = sma.split("stock dd_release(", 1)[1].split("\n}\n", 1)[0]
    assert release.index("dd_pin_off()") < release.index("var_fixangle, 0")
    free = sma.split("public cmd_door_free()", 1)[1].split("\n}\n", 1)[0]
    assert "dd_pin_off()" in free
    for fn in ("public dd_place()", "public dd_sample()"):
        body = sma.split(fn, 1)[1].split("\n}\n", 1)[0]
        died = body.split('log_amx("[DD] ABORT the bot died or left")', 1)[0]
        assert died.rstrip().endswith("dd_pin_off()"), fn
