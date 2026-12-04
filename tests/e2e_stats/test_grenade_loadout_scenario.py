from tests.e2e_stats import grenade_loadout_scenario as g

LOADOUT_OK = "L 12/03 [KTPGrenadeLoadout.amxx] [KTPGrenadeLoadout] Player 5: class=1 config=2 thrown=0 before=2 set=2"
LOADOUT_113 = "L 12/03 [KTPGrenadeLoadout.amxx] [KTPGrenadeLoadout] Player 5: class=1 config=2 thrown=1 before=2"


def _a(loadout_line, ammo, since="0.041", tracked_first=True):
    lines = [
        "[GD] BEGIN leg=a id=5 name=BOT_5 team=1 class=1 type=13 configured=2 ammo=2 window=0.5",
        "[GD] THROWN leg=a id=5 ammo=2->1 ent=120",
        "[GD] SPAWN leg=a id=5",
        "[GD] RELEASED leg=a ent=120",
    ]
    tracked = f"[GD] TRACKED leg=a ent=120 owner=5 wpn=13 since_spawn={since}"
    lines += [tracked, loadout_line] if tracked_first else [loadout_line, tracked]
    lines += [f"[GD] RESULT leg=a id=5 ammo={ammo} expected=2 throws=1", "[GD] END leg=a"]
    return "\n".join(lines)


def _b(loadout_line, ammo, throw_first=True):
    lines = [
        "[GD] BEGIN leg=b id=5 name=BOT_5 team=1 class=1 type=13 configured=2 ammo=2 window=4.0",
        "[GD] SPAWN leg=b id=5",
    ]
    thrown = "[GD] THROWN leg=b id=5 ammo=2->1 ent=121"
    lines += [thrown, loadout_line] if throw_first else [loadout_line, thrown]
    lines += ["[GD] RELEASED leg=b ent=121",
              f"[GD] RESULT leg=b id=5 ammo={ammo} expected=1 throws=1", "[GD] END leg=b"]
    return "\n".join(lines)


def test_leg_a_ok_when_count_kept():
    assert g.judge_leg(_a(LOADOUT_OK, 2), "a")["status"] == "ok"


def test_leg_a_regression_is_the_1_0_13_shape():
    v = g.judge_leg(_a(LOADOUT_113, 1), "a")
    assert v["status"] == "regression"
    assert "detonations are being counted" in v["detail"]


def test_leg_a_detonation_after_processing_is_not_exercised():
    v = g.judge_leg(_a(LOADOUT_113, 1, since="0.700", tracked_first=False), "a")
    assert v["status"] == "not_exercised"


def test_leg_a_no_detonation_is_not_exercised():
    body = _a(LOADOUT_OK, 2).replace("[GD] TRACKED", "[GD] NOPE")
    assert g.judge_leg(body, "a")["status"] == "not_exercised"


def test_leg_b_ok_when_throw_subtracted():
    line = LOADOUT_OK.replace("thrown=0", "thrown=1").replace("set=2", "set=1")
    assert g.judge_leg(_b(line, 1), "b")["status"] == "ok"


def test_leg_b_refund_is_regression():
    assert g.judge_leg(_b(LOADOUT_OK, 2), "b")["status"] == "regression"


def test_leg_b_throw_after_processing_is_not_exercised():
    assert g.judge_leg(_b(LOADOUT_OK, 2, throw_first=False), "b")["status"] == "not_exercised"


def test_abort_is_not_exercised_never_a_pass():
    body = "[GD] ABORT leg=b Loadout is not a test-mode build (no ktp_grenade_loadout_test_delay)"
    assert g.judge_leg(body, "b")["status"] == "not_exercised"


def test_incomplete_drive_is_pipeline():
    assert g.judge_leg("[GD] BEGIN leg=a id=5 configured=2", "a")["status"] == "pipeline"


def test_missing_loadout_line_is_not_exercised():
    body = _a("nothing from loadout", 2)
    assert g.judge_leg(body, "a")["status"] == "not_exercised"


def test_overall_regression_wins():
    legs = [g._leg("a", "regression", "x"), g._leg("b", "not_exercised", "y")]
    assert g.judge(legs)["status"] == "regression"
    assert g.judge([g._leg("a", "ok", ""), g._leg("b", "ok", "")])["status"] == "ok"


def test_ini_sets_every_class_to_the_configured_count():
    rows = [r for r in g.INI.splitlines() if r and not r.startswith(";")]
    assert len(rows) == 23
    assert all(r.endswith(f"= {g.CONFIGURED}") for r in rows)
