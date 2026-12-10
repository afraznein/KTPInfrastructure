"""The veto follows the league's sequence, names the map before a captain
commits, names the teams in its log, and lets staff take back one step."""
from pathlib import Path

import pytest

from app import veto
from conftest import sign_in
from test_team_veto_render import CAPTAIN, MKEY, OPPONENT, TEAM, _setting, seeded  # noqa: F401

STAFF = 100000000000000909
STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


def acts(pool, bo):
    return [x["actor"][0] + x["action"][0] for x in veto.sequence(pool, bo)]


# keep-the-prac buildVetoSequence / ktp.veto_build_sequence, written out.
LEAGUE = {
    (6, 3): ["Tb", "Lb", "Tp", "Lp", "Lb", "Ld"],
    (8, 3): ["Tb", "Lb", "Tp", "Lp", "Lb", "Tb", "Lb", "Ld"],
    (5, 3): ["Tb", "Lb", "Tp", "Lp", "Ld"],
    (8, 1): ["Tb", "Lb", "Tb", "Lb", "Tb", "Lb", "Tb", "Td"],
    (6, 1): ["Tb", "Lb", "Tb", "Lb", "Tb", "Td"],
}


@pytest.mark.parametrize("pool,bo", sorted(LEAGUE), ids=lambda v: str(v))
def test_sequence_is_the_leagues(pool, bo):
    assert acts(pool, bo) == LEAGUE[(pool, bo)]


def test_the_seven_map_pool_is_unchanged():
    # the pool every archived veto ran on: BO3 decider to the top seed, BO1 to the lower
    assert acts(7, 3) == ["Tb", "Lb", "Tp", "Lp", "Lb", "Tb", "Td"]
    assert acts(7, 1) == ["Tb", "Lb", "Tb", "Lb", "Tb", "Lb", "Ld"]


def test_decider_always_goes_to_whoever_banned_last():
    for bo in (1, 3):
        for pool in range(bo + 1, 12):
            s = veto.sequence(pool, bo)
            bans = [x["actor"] for x in s if x["action"] == "ban"]
            assert s[-1]["actor"] == (bans[-1] if bans else "TS"), (pool, bo)


# ── the page ──────────────────────────────────────────────────────────────
STEPS = [{"step_no": 0, "actor": "TS", "action": "ban", "map": "anzio", "side": None,
          "by_discord": CAPTAIN}]


@pytest.fixture
def page(seeded):
    seeded.one.append(("FROM lan_bracket b", {
        "team_a_id": TEAM["id"], "team_b_id": OPPONENT["id"],
        "a_name": TEAM["name"], "b_name": OPPONENT["name"]}))
    seeded.one.append(("FROM lan_settings", _setting({
        "schedule_sun_published": "1",
        "playoff_seeds": '{"1": %d, "2": %d}' % (TEAM["id"], OPPONENT["id"])})))
    seeded.steps = list(STEPS)
    seeded.all.append(("FROM lan_veto", lambda p: seeded.steps))
    seeded.all.append(("FROM lan_admins", [{"discord_id": STAFF, "label": "staff"}]))
    seeded.one.append(("FROM lan_players p JOIN lan_teams t", lambda params: (
        {"player_id": 1, "discord_id": CAPTAIN, "discord_name": "cap", "display_name": "fixture_cpt",
         "steam_id": None, "is_captain": 1, "team_id": OPPONENT["id"], "team_name": OPPONENT["name"],
         "team_tag": OPPONENT["tag"], "seed": 3} if params and params[0] == CAPTAIN else None)))
    return seeded


def test_each_ban_button_asks_first_and_names_its_map(client, page):
    sign_in(client, CAPTAIN, "cap")
    r = client.get(f"/veto/{MKEY}")
    assert r.status_code == 200
    assert 'data-confirm="Ban harrington?' in r.text
    assert 'data-confirm="Ban anzio?' not in r.text          # already banned, no button


def test_a_pick_asks_first_naming_the_chosen_map_and_side(client, page):
    page.steps = [dict(STEPS[0]), {"step_no": 1, "actor": "LS", "action": "ban", "map": "thunder2",
                                   "side": None, "by_discord": CAPTAIN}]
    sign_in(client, STAFF, "staff")             # TS picks next; staff may act for it
    r = client.get(f"/veto/{MKEY}")
    assert "Pick {map} and play it as {side}?" in r.text and "data-confirm-fill" in r.text


def test_confirm_script_fills_the_named_fields_only_when_asked():
    js = (STATIC / "confirm.js").read_text(encoding="utf-8")
    assert 'hasAttribute("data-confirm-fill")' in js and "form.elements[k]" in js


def test_the_log_names_the_teams(client, page):
    r = client.get(f"/veto/{MKEY}")
    log = r.text.split("So far</h2>", 1)[1]
    assert TEAM["name"] in log and "banned <strong>anzio</strong>" in log
    assert "<li>TS " not in log
    assert f"banned by {TEAM['name']}" in r.text


def test_only_staff_see_undo_and_it_names_the_step(client, page):
    sign_in(client, CAPTAIN, "cap")
    assert "Undo last step" not in client.get(f"/veto/{MKEY}").text
    sign_in(client, STAFF, "staff")
    r = client.get(f"/veto/{MKEY}")
    assert f"Undo the last step: {TEAM['name']} ban anzio?" in r.text
    assert 'name="step_no" value="0"' in r.text


def test_undo_removes_only_the_last_step_and_records_it(client, page):
    sign_in(client, STAFF, "staff")
    r = client.post(f"/admin/veto/{MKEY}/undo", data={"step_no": "0"}, follow_redirects=False)
    assert r.status_code == 303
    flat = [" ".join(w.split()) for w in page.writes]
    assert any(w.startswith("INSERT INTO lan_admin_audit") and "FROM lan_veto WHERE" in w for w in flat)
    assert any(w.startswith("DELETE FROM lan_veto WHERE") and "step_no=%s" in w for w in flat)
    assert not any("lan_bracket" in w for w in flat)          # unfinished veto: the bracket map stays


def test_undoing_a_finished_veto_clears_its_maps(client, page, monkeypatch):
    monkeypatch.setattr(veto, "pool_maps", lambda: ["anzio", "harrington", "thunder2"])
    page.steps = [{"step_no": 0, "actor": "TS", "action": "pick", "map": "anzio", "side": "Allies", "by_discord": 1},
                  {"step_no": 1, "actor": "LS", "action": "pick", "map": "harrington", "side": "Axis", "by_discord": 1},
                  {"step_no": 2, "actor": "TS", "action": "decider", "map": "thunder2", "side": "Allies", "by_discord": 1}]
    sign_in(client, STAFF, "staff")
    r = client.post(f"/admin/veto/{MKEY}/undo", data={"step_no": "2"}, follow_redirects=False)
    assert r.status_code == 303
    assert any("UPDATE lan_bracket SET `map`=NULL" in w for w in page.writes)


@pytest.mark.parametrize("step", ["1", "", "x", "٠"])
def test_undo_of_a_step_that_is_not_the_last_is_refused(client, page, step):
    sign_in(client, STAFF, "staff")
    r = client.post(f"/admin/veto/{MKEY}/undo", data={"step_no": step}, follow_redirects=False)
    assert r.status_code == 400 and page.writes == []


def test_undo_is_staff_only(client, page):
    sign_in(client, CAPTAIN, "cap")
    r = client.post(f"/admin/veto/{MKEY}/undo", data={"step_no": "0"}, follow_redirects=False)
    assert r.status_code in (403, 303) and page.writes == []
