"""Follow-ups to the invite and captain pass: the result-flag alert's escaping and
link, masters-only staff grants, no new invite links once rosters close, a warned
staff add over the roster max, the captain's header and roster wording, what-if
sizing from the seat total, and animated WebP metadata. Ids are synthetic."""
import re
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from app import auth, bracket, config, photos, stations, terms
from app import schedule as sched
from app.routes import admin_routes
from app.templating import templates
from conftest import session_of
import test_result_flags as rf
from test_result_flags import board  # noqa: F401  (fixture)
import test_team_registration as tr
from test_team_registration import cfg, sdb, team_with_invite  # noqa: F401  (fixtures)
from test_gallery_upload_rules import IDENT, JSON, PLAYER, _roster, photo_dir  # noqa: F401  (fixture)


# ── the result-flag staff alert ──────────────────────────────────────────
def test_the_flag_alert_escapes_names_and_links_the_configured_site(client, board, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, base_url="https://lan.example"))
    monkeypatch.setitem(rf.PEOPLE, rf.CAP_B, dict(rf.ident(rf.CAP_B, rf.TEAM_B, name="b_cap*"),
                                                   team_name="[Bravo](https://bad.example)"))
    board.match.update(a_name="**Alpha**", b_name="Bra_vo")
    rf.sign_in(client, rf.CAP_B)
    r = client.post("/result/flag", data={"scope": "schedule", "ref": "7", "note": "wrong"},
                    headers={"host": "forged.example"}, follow_redirects=False)
    assert r.status_code == 303
    [alert] = board.alerts
    assert "**b\\_cap\\***" in alert and "\\[Bravo\\]\\(https\\://bad.example\\)" in alert
    assert "\\*\\*Alpha\\*\\* v Bra\\_vo" in alert
    assert alert.endswith("https://lan.example/admin") and "forged.example" not in alert


def test_the_flag_alert_still_links_the_request_without_a_real_base(client, board):
    rf.sign_in(client, rf.CAP_B)
    rf.flag(client)
    [alert] = board.alerts
    assert alert.endswith("http://testserver/admin")                  # control: no base set, as before


def test_the_other_captains_dm_escapes_team_names(client, board):
    board.match.update(score_a=None, score_b=None, status="pending", winner_team_id=None,
                       a_name="A*", b_name="B_")
    rf.sign_in(client, rf.CAP_A)
    client.post("/schedule/report", data={"match_id": "7", "score_a": "100", "score_b": "90"},
                follow_redirects=False)
    [(_teams, text)] = board.dms
    assert "**A\\* 100-90 B\\_**" in text


# ── only a master grants or revokes staff ────────────────────────────────
MASTER, STAFF, NEWBIE = 900000000000000001, 900000000000000002, 900000000000000003


@pytest.fixture
def staff(client, fake_db, monkeypatch):
    s = replace(config.settings, admin_discord_ids=frozenset({MASTER, STAFF}),
                master_admin_discord_ids=frozenset({MASTER}))
    for mod in (auth, admin_routes):
        monkeypatch.setattr(mod, "settings", s)
    fake_db.admins = [{"discord_id": NEWBIE, "label": "newbie", "added_at": None, "added_by": MASTER}]
    fake_db.add("FROM lan_admins ORDER BY added_at", lambda p: fake_db.admins)
    fake_db.add("SELECT label FROM lan_admins", lambda p: {"label": "newbie"})
    fake_db.add("FROM lan_players p", [])
    fake_db.add("SELECT display_name FROM lan_players", None)
    monkeypatch.setattr(sched, "get_matches", lambda *a: [])
    monkeypatch.setattr(bracket, "get_bracket", lambda *a: [])

    def as_(who):
        tr.sign_in(client, who)
        return client
    return as_


@pytest.mark.parametrize("path,did", [("/admin/staff/add", 900000000000000009),
                                      ("/admin/staff/remove", NEWBIE)])
def test_ordinary_staff_cannot_grant_or_revoke(staff, fake_db, path, did):
    r = staff(STAFF).post(path, data={"discord_id": str(did)}, follow_redirects=False)
    assert r.status_code == 403
    assert fake_db.writes == []


@pytest.mark.parametrize("path,did,action", [("/admin/staff/add", 900000000000000009, "staff_add"),
                                             ("/admin/staff/remove", NEWBIE, "staff_remove")])
def test_a_master_grants_and_revokes_with_the_audit_row(staff, fake_db, path, did, action):
    r = staff(MASTER).post(path, data={"discord_id": str(did)}, follow_redirects=False)
    assert r.status_code == 303
    [txn] = fake_db.txns
    assert txn[-1].startswith("INSERT INTO lan_admin_audit")
    assert [p for s, p in fake_db.writes if s.startswith("INSERT INTO lan_admin_audit")][0][2] == action


def test_the_staff_page_shows_the_controls_to_masters_only(staff):
    plain = staff(STAFF).get("/admin/staff-access").text
    assert "Grant staff</button>" not in plain and ">Revoke</button>" not in plain
    assert "Ask a master to grant or revoke staff access." in plain
    master = staff(MASTER).get("/admin/staff-access").text
    assert "Grant staff</button>" in master and ">Revoke</button>" in master
    assert "Ask a master" not in master


# ── no new invite link once rosters close ────────────────────────────────
LOCKED = "2020-01-01T00:00:00+00:00"


def test_staff_see_no_new_link_once_rosters_lock(client, sdb, cfg, team_with_invite):
    tr.sign_in(client, tr.ADMIN)
    assert "New link</button>" in client.get("/admin/registration").text      # control: open
    cfg(roster_lock_at=LOCKED)
    page = client.get("/admin/registration").text
    assert "New link</button>" not in page
    assert "Rosters closed: links can no longer be accepted." in page


def test_staff_new_link_after_the_lock_is_refused_and_changes_nothing(client, sdb, cfg, team_with_invite):
    cfg(roster_lock_at=LOCKED)
    iid = sdb.one("SELECT id FROM lan_invites")["id"]
    tr.sign_in(client, tr.ADMIN)
    r = tr.post(client, "/admin/registration/invite/resend", invite_id=str(iid))
    assert r.status_code == 303
    assert sdb.one("SELECT send_count FROM lan_invites")["send_count"] == 1
    assert sdb.count("lan_admin_audit", action="invite_resend") == 0
    assert "Rosters are locked." in client.get("/admin/registration").text


# ── staff add over the roster max ────────────────────────────────────────
@pytest.fixture
def small_roster(client, sdb, cfg, monkeypatch):
    cfg(roster_max=2)
    monkeypatch.setattr(admin_routes, "settings", replace(admin_routes.settings, edition=tr.NEW))
    tr.sign_in(client, tr.CAPTAIN, "cap")
    assert tr.register(client).status_code == 303
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    tr.sign_in(client, tr.ADMIN)

    def add(alias, steam):
        return tr.post(client, "/admin/player/add", team_id=str(tid), display_name=alias, steam_id=steam)
    return tid, add


def test_an_add_within_the_max_says_nothing_extra(client, sdb, small_roster):
    tid, add = small_roster
    r = add("second", tr.STEAM_B)
    assert r.status_code == 303 and "roster max" not in session_of(client)[admin_routes.ROSTERS_RESULT]["text"]
    assert "over roster max" not in sdb.one("SELECT new_value FROM lan_admin_audit "
                                            "WHERE action='player_add'")["new_value"]


def test_an_add_past_the_max_goes_through_with_a_warning_and_a_logged_note(client, sdb, small_roster):
    tid, add = small_roster
    add("second", tr.STEAM_B)
    r = add("third", tr.STEAM_C)
    assert r.status_code == 303 and r.headers["location"].endswith(f"#team-{tid}")
    assert sdb.count("lan_players", team_id=tid) == 3
    result = session_of(client)[admin_routes.ROSTERS_RESULT]
    assert result["ok"] is False and "3 of 2" in result["text"]
    notes = [r["new_value"] for r in sdb.query_all(
        "SELECT new_value FROM lan_admin_audit WHERE action='player_add' ORDER BY id")]
    assert notes[-1].endswith("(over roster max: 3 of 2)") and "over" not in notes[0]


def test_an_unreadable_count_never_blocks_the_add(fake_db, monkeypatch):
    def boom(*_a):
        raise RuntimeError("down")
    monkeypatch.setattr(admin_routes.reg, "roster_used", boom)
    assert admin_routes._over_roster_max(1) == ""


def test_the_add_form_warns_before_a_full_team_goes_over():
    src = (Path(admin_routes.__file__).parents[1] / "templates" / "admin_rosters.html").read_text(encoding="utf-8")
    assert "adding a player puts it at {{ t.used + 1 }} of {{ roster_max }}" in src


# ── the captain's header and roster ──────────────────────────────────────
def cta(html):
    return re.findall(r'<a class="site-cta[^"]*" href="[^"]*"[^>]*>([^<]*)</a>', html.split("</nav>", 1)[0])


def test_a_captain_is_not_offered_register_a_team(client, sdb, cfg, monkeypatch):
    monkeypatch.setitem(templates.env.globals, "event_phase", lambda: "register")
    tr.sign_in(client, tr.OTHER)
    assert cta(client.get("/registration").text) == ["Register a team"]       # control: no team yet
    tr.sign_in(client, tr.CAPTAIN, "cap")
    assert tr.register(client).status_code == 303
    html = client.get("/registration").text
    assert cta(html) == [] and 'id="nav-manage"' in html


def test_the_captain_keeps_the_event_button_outside_the_register_phase(client, sdb, cfg, monkeypatch):
    monkeypatch.setitem(templates.env.globals, "event_phase", lambda: "event")
    tr.sign_in(client, tr.CAPTAIN, "cap")
    tr.register(client)
    assert cta(client.get("/registration").text) == ["Today&#39;s matches"]


def test_the_static_header_hides_register_a_team_for_a_captain():
    from test_header_parity import SITE
    src = (SITE / "build_site.py").read_text(encoding="utf-8")
    assert 'var reg = $("nav-register");' in src and "reg.hidden = !!(team && s.is_captain);" in src


def test_the_roster_head_counts_signed_in_and_staff_added(client, sdb, cfg, monkeypatch):
    monkeypatch.setattr(admin_routes, "settings", replace(admin_routes.settings, edition=tr.NEW))
    tr.sign_in(client, tr.CAPTAIN, "cap")
    tr.register(client)
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    assert "1 signed in, 0 added by staff" in client.get("/register").text
    tr.sign_in(client, tr.ADMIN)
    tr.post(client, "/admin/player/add", team_id=str(tid), display_name="walkin", steam_id=tr.STEAM_B)
    tr.sign_in(client, tr.CAPTAIN, "cap")
    page = client.get("/register").text
    assert "1 signed in, 1 added by staff" in page and " confirmed · " not in page


# ── what-if sizing follows the seat total ────────────────────────────────
def seats(fake_db, n):
    fake_db.add("SELECT s.k, s.v FROM lan_settings s",
                [{"k": terms.key(config.edition(), "seats"), "v": str(n)}])


def test_a_what_if_field_is_sized_by_the_default_seats_with_none_set(fake_db):
    assert stations.seat_capacity() == stations.match_capacity(stations.VENUE_PCS)
    assert sched.slot_plan(10) == sched.match_slots(sched.schedule_for(10), stations.match_capacity())
    assert bracket.layout_for(10) is bracket.LAYOUTS[10]


def test_a_what_if_field_is_sized_by_the_staff_seat_total(fake_db):
    seats(fake_db, 36)
    assert stations.seat_capacity() == 3
    assert sched.slot_plan(10) == sched.match_slots(sched.schedule_for(10), 3)
    assert sched.slot_plan(10) != sched.match_slots(sched.schedule_for(10), stations.match_capacity())
    small = bracket.layout_for(10)
    assert small is not bracket.LAYOUTS[10] and small["timetable"] == bracket.layout_for(10, 3)["timetable"]
    assert bracket.sunday_timetable(10) == small["timetable"]
    assert bracket.generated_layout(9) == bracket.generated_layout(9, 3)


def test_a_given_capacity_still_wins_over_the_seats(fake_db):
    seats(fake_db, 36)
    assert bracket.layout_for(10, 9) is bracket.LAYOUTS[10]


# ── animated WebP ────────────────────────────────────────────────────────
Image = pytest.importorskip("PIL.Image")


def _animated(path, orientation=1):
    ex = Image.Exif()
    ex[0x0112] = orientation
    ex[0x010F] = "PhoneMaker"
    frames = [Image.new("RGB", (12, 8), c) for c in ((200, 0, 0), (0, 200, 0), (0, 0, 200))]
    frames[0].save(path, "WEBP", save_all=True, append_images=frames[1:], duration=80, loop=0,
                   lossless=True, exif=ex.tobytes(), xmp=b"<x:xmpmeta>home</x:xmpmeta>")


def _frames(path):
    with Image.open(path) as im:
        out = []
        for i in range(im.n_frames):
            im.seek(i)
            out.append(im.convert("RGBA").tobytes())
        return out, dict(im.info)


def test_an_animated_webp_loses_exif_and_xmp_and_keeps_every_frame(tmp_path):
    p = tmp_path / "a.webp"
    _animated(p)
    chunks = [c for c, _ in photos._webp_chunks(p.read_bytes())]
    assert b"EXIF" in chunks and b"XMP " in chunks                      # control: the fixture carries them
    before, _ = _frames(p)
    assert photos.carries_metadata(p) is True
    assert photos.strip_metadata(p) is True
    after, info = _frames(p)
    assert after == before and len(after) == 3
    data = p.read_bytes()
    chunks = photos._webp_chunks(data)
    assert not {c for c, _ in chunks} & {b"EXIF", b"XMP "}
    assert dict(chunks)[b"VP8X"][0] & 0x0C == 0                           # the header no longer claims them
    assert int.from_bytes(data[4:8], "little") == len(data) - 8
    assert "exif" not in info and "xmp" not in info
    assert photos.carries_metadata(p) is False and photos.strip_metadata(p) is False
    assert not list(tmp_path.glob("*.strip"))


def test_a_rotated_animated_webp_is_refused_and_left_alone(tmp_path):
    p = tmp_path / "r.webp"
    _animated(p, orientation=6)
    want = p.read_bytes()
    with pytest.raises(ValueError):
        photos.strip_metadata(p)
    assert p.read_bytes() == want and not list(tmp_path.glob("*.strip"))


@pytest.mark.parametrize("data", [b"RIFF\x00\x00\x00\x00WEBQ", b"RIFF\xff\x00\x00\x00WEBP",
                                  b"RIFF\x10\x00\x00\x00WEBPVP8X\xff\x00\x00\x00"])
def test_malformed_webp_framing_is_refused(data):
    with pytest.raises(ValueError):
        photos._webp_chunks(data)


def test_an_animated_webp_upload_is_stored_without_its_metadata(client, fake_db, photo_dir, tmp_path_factory):
    src = tmp_path_factory.mktemp("src") / "src.webp"
    _animated(src)
    _roster(fake_db, IDENT)
    tr.sign_in(client, PLAYER)
    r = client.post("/gallery/upload", files={"file": ("loop.webp", src.read_bytes())}, headers=JSON)
    assert r.json()["ok"], r.text
    [stored] = [p for p in photo_dir.iterdir() if p.suffix == ".webp" and "-thumb" not in p.name]
    assert not {c for c, _ in photos._webp_chunks(stored.read_bytes())} & {b"EXIF", b"XMP "}
    assert len(_frames(stored)[0]) == 3


def test_the_backfill_tool_strips_animated_webp(tmp_path, fake_db, monkeypatch, capsys):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import strip_photo_exif
    monkeypatch.setattr(photos, "settings", replace(config.settings, photo_dir=str(tmp_path)))
    _animated(tmp_path / "000001.webp")
    fake_db.add("SELECT id, stored_name FROM lan_photos", [{"id": 1, "stored_name": "000001.webp"}])
    assert strip_photo_exif.main([]) == 0
    assert "would strip 1" in capsys.readouterr().out
    assert strip_photo_exif.main(["--apply"]) == 0
    assert not {c for c, _ in photos._webp_chunks((tmp_path / "000001.webp").read_bytes())} & {b"EXIF", b"XMP "}
    assert strip_photo_exif.main(["--apply"]) == 0
    assert "stripped 0, already clean 1" in capsys.readouterr().out
