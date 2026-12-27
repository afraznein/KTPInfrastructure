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
