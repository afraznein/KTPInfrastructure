from __future__ import annotations

from pathlib import Path

from scripts import match_analytics as analytics
from tests.e2e_stats.ephemeral_mysql import EphemeralMysql


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/e2e_stats/fixtures/analytics-phase-a-contract.sql"


def _schema23_position_evidence():
    revision = "a" * 64
    capabilities = (
        "frag_context,damage,position,assist,life,break,flag_state,flag_position,"
        "objective_attempt,team_membership,grenade_entity,position_state,"
        "map_revision,sequence,health"
    )
    manifests = [{
        "half": 1, "schema_version": 23, "capabilities": capabilities,
        "position_interval": 2.0, "map_revision_algorithm": "sha256",
        "map_revision_sha256": revision,
    }]
    health = [{
        "half": 1, "event_type": event_type,
        "attempted": 1 if event_type == "position" else 0,
        "enqueued": 1 if event_type == "position" else 0,
        "dropped": 0, "emitted": 1 if event_type == "position" else 0,
        "daemon_received": 1 if event_type == "position" else 0,
        "daemon_accepted": 1 if event_type == "position" else 0,
        "daemon_rejected": 0, "correlation_failure_count": 0,
        "sequence_gap_count": 0, "duplicate_or_reordered_count": 0,
    } for event_type in analytics.CAPTURE_EVENT_TYPES]
    positions = [{
        "half": 1, "is_alive": 1, "is_spectator": 0,
        "map_revision_sha256": revision,
    }]
    return manifests, health, positions


def _schema24_position_evidence():
    # ENGINE_STATS_EXPANSION_PLAN_20260909.md wave 0: schema 24 adds "shot"
    # but carries the same position_state/map_revision contract schema 23
    # does. Regression coverage for the fix in evaluate_capture_authorization
    # / evaluate_position_provenance -- both used an exact {22,23} / != 23
    # schema check that would have rejected this evidence outright.
    manifests, health, positions = _schema23_position_evidence()
    manifests[0]["schema_version"] = 24
    manifests[0]["capabilities"] += ",shot"
    return manifests, health, positions


def _health_rows(event_types, half=1):
    return [{
        "half": half, "event_type": event_type,
        "attempted": 1, "enqueued": 1, "dropped": 0, "emitted": 1,
        "daemon_received": 1, "daemon_accepted": 1, "daemon_rejected": 0,
        "correlation_failure_count": 0, "sequence_gap_count": 0,
        "duplicate_or_reordered_count": 0,
    } for event_type in event_types]


def _health_errors(event_types):
    """Errors evaluate_capture_authorization raises about health TYPES only."""
    manifests, _, _ = _schema23_position_evidence()
    result = analytics.evaluate_capture_authorization(
        {1}, manifests, _health_rows(event_types))
    return [e for e in result["errors"]
            if "health type" in e or "repeats" in e]


def test_a_producer_emitting_only_the_required_health_types_is_accepted():
    assert _health_errors(analytics.CAPTURE_EVENT_TYPES) == []


def test_a_newer_producer_emitting_an_optional_health_type_is_accepted():
    """Schema 24 adds a `shot` health row -- 12 rows, not 11.

    `ksc_emit_health` loops over every event type the plugin knows, so a plugin
    that gains a stream gains a health row. Comparing for exact equality broke
    on the first match a newer plugin played, reporting every half malformed
    while nothing was wrong.
    """
    types = tuple(analytics.CAPTURE_EVENT_TYPES) + ("shot",)
    assert _health_errors(types) == []


def test_the_move_census_health_type_is_accepted_as_optional():
    """KTPAMXX #142 emits a `move` health row; it must not read as unknown."""
    types = tuple(analytics.CAPTURE_EVENT_TYPES) + ("move",)
    assert _health_errors(types) == []


def test_the_aim_vis_health_type_is_accepted_as_optional():
    """Listed before its producer exists, which is the whole point.

    `ksc_emit_health` loops over the plugin's whole event enum, so the first
    build that gains the aim-vis stream emits a health row for it whether or not
    it announces the capability. An unknown type fails `capture_health` for every
    half -- which is what `move` did on 2026-09-29: four Lane B assertions and a
    report authorization, over a stream that was working.
    """
    types = tuple(analytics.CAPTURE_EVENT_TYPES) + ("aim_vis",)
    assert _health_errors(types) == []


def test_the_shot_miss_health_type_is_accepted_as_optional():
    """Same shape as the two above, and registered the same way round: ahead of
    the build that emits it, because the health row comes off the plugin's event
    enum rather than off the capabilities it announces."""
    types = tuple(analytics.CAPTURE_EVENT_TYPES) + ("shot_miss",)
    assert _health_errors(types) == []


def test_a_missing_required_health_type_is_still_an_error():
    """The point of the list: a stream that went dark must be caught."""
    types = tuple(t for t in analytics.CAPTURE_EVENT_TYPES if t != "damage")
    errors = _health_errors(types)
    assert errors and any("damage" in e for e in errors)


def test_an_unknown_health_type_is_still_an_error():
    types = tuple(analytics.CAPTURE_EVENT_TYPES) + ("not_a_real_stream",)
    errors = _health_errors(types)
    assert errors and any("not_a_real_stream" in e for e in errors)


def test_a_repeated_health_type_is_still_an_error():
    types = tuple(analytics.CAPTURE_EVENT_TYPES) + ("damage",)
    errors = _health_errors(types)
    assert errors and any("repeats" in e for e in errors)


def test_schema23_position_provenance_authorizes_exact_state_and_revision():
    manifests, health, positions = _schema23_position_evidence()
    result = analytics.evaluate_position_provenance(
        {1}, manifests, health, positions
    )
    assert result["authorized"] is True
    assert result["captured_bsp_sha256"] == "a" * 64
    assert result["health_accepted"] == result["rows"] == 1
    assert result["invalid_state_rows"] == 0
    assert result["revision_mismatch_rows"] == 0


def test_schema24_position_provenance_authorizes_the_same_contract_as_schema23():
    manifests, health, positions = _schema24_position_evidence()
    result = analytics.evaluate_position_provenance(
        {1}, manifests, health, positions
    )
    assert result["authorized"] is True
    assert result["captured_bsp_sha256"] == "a" * 64
    assert result["health_accepted"] == result["rows"] == 1
    assert result["invalid_state_rows"] == 0
    assert result["revision_mismatch_rows"] == 0


def test_schema23_position_provenance_fails_closed_on_missing_state_or_mismatch():
    manifests, health, positions = _schema23_position_evidence()
    positions[0]["is_spectator"] = None
    positions[0]["map_revision_sha256"] = "b" * 64
    result = analytics.evaluate_position_provenance(
        {1}, manifests, health, positions
    )
    assert result["authorized"] is False
    assert result["invalid_state_rows"] == 1
    assert result["revision_mismatch_rows"] == 1


def test_schema23_position_provenance_reconciles_persistence_to_health():
    manifests, health, positions = _schema23_position_evidence()
    health_row = next(row for row in health if row["event_type"] == "position")
    for field in ("attempted", "enqueued", "emitted", "daemon_received", "daemon_accepted"):
        health_row[field] = 2
    result = analytics.evaluate_position_provenance(
        {1}, manifests, health, positions
    )
    assert result["authorized"] is False
    assert result["health_accepted"] == 2
    assert result["rows"] == 1
    assert result["persistence_mismatch_halves"] == [1]


def _assert_no_raw_position_payload(value):
    forbidden = {
        "pos_x", "pos_y", "pos_z", "pos_victim_x", "pos_victim_y",
        "pos_victim_z", "killer_pos_x", "killer_pos_y", "killer_pos_z",
        "victim_pos_x", "victim_pos_y", "victim_pos_z", "heatmap", "paths",
    }
    if isinstance(value, dict):
        assert forbidden.isdisjoint(value)
        for child in value.values():
            _assert_no_raw_position_payload(child)
    elif isinstance(value, list):
        for child in value:
            _assert_no_raw_position_payload(child)


def test_contract_fixture_generates_complete_private_report(tmp_path):
    """Exercise every checked-in query against an actual isolated database."""
    with EphemeralMysql.start(parent=tmp_path) as db:
        analytics.load_fixture(db, FIXTURE)
        assert analytics.discover_match_ids(db) == ["phase-a-contract-TEST"]
        producer_frags = analytics.query_rows(
            db, "frag_context_fact.sql", "phase-a-contract-TEST"
        )
        life_rows = analytics.query_rows(
            db, "life_boundary_fact.sql", "phase-a-contract-TEST"
        )
        damage_rows = analytics.query_rows(
            db, "damage_timeline_fact.sql", "phase-a-contract-TEST"
        )
        assist_rows = analytics.query_rows(
            db, "assist_timeline_fact.sql", "phase-a-contract-TEST"
        )
        report = analytics.build_report(db, "phase-a-contract-TEST", FIXTURE)

    assert len(producer_frags) == 12
    assert {(row["half"], row["victim_id"], row["game_time"])
            for row in producer_frags} == {
        (row["half"], row["player_id"], row["game_time"])
        for row in life_rows
        if row["boundary_kind"] == "end" and row["reason"] == "death"
    }
    assert {(row["half"], row["game_time"])
            for row in producer_frags if row["half"] == 2} == {
        (2, 20.0), (2, 40.0), (2, 60.0),
        (2, 80.0), (2, 100.0), (2, 120.0),
    }
    crossed_half = next(
        row for row in damage_rows
        if row["attacker_id"] == 7 and row["victim_id"] == 1
    )
    assert crossed_half["stored_half"] == 1
    assert crossed_half["producer_half"] == crossed_half["half"] == 2
    assert [(row["half"], row["game_time"])
            for row in assist_rows] == [(1, 15.0), (1, 35.0), (2, 15.0)]

    assert report["quality"]["status"] == "PASS"
    assert [team["team_name"] for team in report["teams"]] == ["Allies", "Axis"]
    assert len(report["players"]) == 12
    assert sum(row["assists"] for row in report["assists"]) == 3
    assert len(report["weapons"]) == 12
    assert len(report["capture_events"]) == 2
    assert report["positional"] == {
        "privacy": "aggregate_only",
        "aggregate_sample_count": 12,
    }
    assert all("position_samples" not in player for player in report["players"])
    # One sample per player: sampled, so a measured 0 s span, not unknown.
    assert [player["observed_seconds"] for player in report["players"]] == [0] * 12
    assert sum(player["kills"] for player in report["players"]) == 12
    assert sum(player["damage_dealt"] for player in report["players"]) == 1080
    assert sum(player["damage_taken"] for player in report["players"]) == 1080

    # Objective score (ktp_match_stats.score) and grenade damage/kills: both
    # additive box-score columns, both summed into report["teams"] the same
    # way kills/damage already are.
    assert sum(player["score"] for player in report["players"]) == 4
    by_id = {player["player_id"]: player for player in report["players"]}
    assert by_id[1]["score"] == 2 and by_id[2]["score"] == 1 and by_id[8]["score"] == 1
    assert all(player["grenade_damage"] == 0 for player in report["players"])
    assert all(player["grenade_damage_taken"] == 0 for player in report["players"])
    assert all(player["grenade_kills"] == 0 for player in report["players"])
    for team in report["teams"]:
        assert team["score"] == sum(
            p["score"] for p in report["players"] if p["team"] == team["team"]
        )
        assert team["kills_per_minute"] == round(
            team["kills"] * 60.0 / report["match"]["duration_seconds"], 3
        )
        assert team["points_per_minute"] == round(
            team["score"] * 60.0 / report["match"]["duration_seconds"], 3
        )
        assert team["grenade_kills"] == 0
        assert team["grenade_damage"] == 0
        assert team["grenade_damage_taken"] == 0
    assert report["source_coverage"] == {
        "per_hit_damage": True,
        "damage_event_clock": True,
        "capture_credits": True,
        "positions": True,
        "statsme": True,
        "statsme2": True,
        "legacy_match_cache": True,
        "assists": True,
        "flag_ownership": True,
        "flag_positions": True,
        "frag_context": True,
        "frag_event_clock": True,
        "life_boundaries": True,
        "assist_context": True,
        "position_liveness": True,
        "capture_health": False,
        "objective_attempts": False,
        "grenade_entities": False,
        "player_halves": True,
        "break_producer_half": False,
        "break_event_clock": False,
        "causal_links": False,
        # Migrations 032-034 and the AC ledger are not in the phase-a fixture:
        # probed, absent, and every dependent box-score key is None.
        "wave1_fields": False,
        "score_events": False,
        "duel_stats": False,
        "grenade_throws": False,
        "shot_events": False,
        "ac_weapon_fires": False,
        "net_intervals": False,
        "net_sessions": False,
        "net_clients": False,
        "client_settings": False,
        "shot_ping": False,
    }
    assert all(player[key] is None for player in report["players"]
               for key in analytics.WAVE_PLAYER_KEYS + analytics.AIM_PLAYER_KEYS)
    assert report["player_halves"]["status"] == "available"
    assert report["player_halves"]["reconciled"] is True
    assert report["kill_streaks"]["status"] == "available"
    assert report["kill_streaks"]["coverage"]["unordered_frags"] == 0
    assert report["weapon_sides"]["reconciled"] is True
    assert report["duels_by_side"]["reconciled"] is True
    assert report["player_classes"]["status"] == "available"
    assert report["in_game_result"]["status"] == "unavailable"
    assert report["in_game_result"]["flags"] == ["observer-root-not-configured"]
    # A withheld stream names itself and says why: the silent absence is the
    # defect per-stream authorization exists to fix.
    absent = "no capture telemetry was recorded for this match"
    assert report["telemetry_lifecycles"] == {
        "privacy": "aggregate_public_private_timeline",
        "objective_attempts": {
            "status": "not_captured", "stream": "objective_attempt",
            "withheld_reason": absent,
        },
        "grenade_entities": {
            "status": "not_captured", "stream": "grenade_entity",
            "withheld_reason": absent,
        },
        "private_facts": {
            "objective_attempt_timeline": [],
            "grenade_entity_timeline": [],
        },
    }
    for player in report["players"]:
        if player["deaths"]:
            assert player["damage_per_life"] == round(
                player["damage_dealt"] / player["deaths"], 2
            )
        else:
            assert player["damage_per_life"] is None
    # Literal on purpose: a bump regenerates the whole corpus, so it should
    # cost a deliberate edit here rather than tracking the constant silently.
    assert report["schema_version"] == 48
    # The generator hands KOST-F its two extra feeds, or says which is missing:
    # a share is published exactly when both are available.
    fights = report["shadow_explorations"]["flag_fights"]
    if fights["status"] == "available":
        coverage = fights["source_coverage"]
        fed = coverage["damage"]["available"] and coverage["objective_actions"]["available"]
        assert all((p["kost_f"] is not None) == (fed and p["kast_f"] is not None)
                   for p in fights["players"])
    # Migration 054 is not in this fixture: the death-group block says the
    # columns are absent and carries no numbers at all.
    assert report["death_group"]["status"] == "unavailable"
    assert report["death_group"]["halves"] == []
    # The contract fixture carries no net telemetry tables, so the block must
    # say so rather than publish zeros.
    assert report["connection"]["status"] == "unavailable"
    assert report["connection"]["players"] == []
    assert report["shadow_timelines"]["status"] == "available"
    assert len(report["shadow_timelines"]["opening_duels"]) == 2
    assert report["shadow_timelines"]["fast_multikills"] == []
    assert report["shadow_timelines"]["trade_analysis"]["status"] == "available"
    assert report["shadow_timelines"]["revenge_events"] == []
    explorations = report["shadow_explorations"]
    assert explorations["definition_version"] == 2
    assert explorations["privacy"] == "private_shadow_only"
    assert explorations["writes"] is False
    assert explorations["rating_impact"] is False
    for metric in (
        "damage_conversion", "objective_pressure", "weapon_engagement", "life_kat"
    ):
        assert {
            "definition_version", "status", "source_coverage", "confidence",
            "visibility", "rating_effect",
        }.issubset(explorations[metric])
        assert explorations[metric]["visibility"] == "private_shadow_only"
        assert explorations[metric]["rating_effect"] is False
    assert explorations["damage_conversion"]["status"] == "available"
    assert sum(row["damage_total"]
               for row in explorations["damage_conversion"]["players"]) == 1080
    assert explorations["objective_pressure"]["status"] == "partial"
    assert explorations["objective_pressure"]["confidence"]["level"] == "low"
    assert explorations["objective_pressure"]["source_coverage"][
        "position_samples"
    ]["temporal"]["distinct_snapshot_count"] == 2
    assert explorations["objective_pressure"]["raw_paths_returned"] is False
    assert explorations["objective_pressure"]["raw_timelines_included"] is False
    assert explorations["weapon_engagement"]["status"] == "available"
    assert explorations["weapon_engagement"]["summary"][
        "mean_kill_time_separation_units"
    ] == 500.0
    assert explorations["life_kat"]["status"] == "available"
    assert explorations["life_kat"]["parameters"][
        "live_freeze_classification"
    ] == "unavailable"
    assert explorations["life_kat"]["aggregate"]["eligible_lives"] == 12
    assert explorations["life_kat"]["raw_timelines_included"] is False
    assert explorations["weapon_engagement"]["raw_timelines_included"] is False
    engagement_players = explorations["weapon_engagement"]["player_profiles"]
    assert sum(p["kills_observed"] for p in engagement_players) == \
        explorations["weapon_engagement"]["summary"]["kills_observed"]
    hit_location = explorations["kill_hit_location"]
    assert hit_location["summary"]["kills_observed"] == \
        sum(p["kills_observed"] for p in hit_location["players"])
    _assert_no_raw_position_payload(report)


def test_mismatched_producer_context_is_reported_and_fails_closed(tmp_path):
    with EphemeralMysql.start(parent=tmp_path) as db:
        analytics.load_fixture(db, FIXTURE)
        db.sql("""
INSERT INTO hlstats_Events_Frags
  (eventTime,match_id,killerId,victimId,weapon,headshot,half,
   pos_x,pos_y,pos_z,pos_victim_x,pos_victim_y,pos_victim_z,
   frag_context_recorded,producer_match_id,producer_half,game_time,event_epoch)
VALUES
  ('2026-08-16 20:09:00','phase-a-contract-TEST',90,91,'decoy',0,1,
   0,0,0,300,400,0,1,'different-TEST',NULL,540,
   UNIX_TIMESTAMP('2026-08-16 20:09:00'));
INSERT INTO ktp_damage_events
  (match_id,half,attacker_id,victim_id,weapon,damage_capped,hitplace,
   game_time,event_time,producer_match_id,producer_half,event_epoch)
VALUES
  ('phase-a-contract-TEST',1,1,7,'decoy',5,2,540,
   '2026-08-16 20:09:00','different-TEST',NULL,
   UNIX_TIMESTAMP('2026-08-16 20:09:00'));
INSERT INTO hlstats_Events_PlayerPlayerActions
  (eventTime,match_id,playerId,victimId,actionId)
VALUES
  ('2026-08-16 20:09:05','phase-a-contract-TEST',4,10,1);
""")
        selected_frags = analytics.query_rows(
            db, "frag_context_fact.sql", "phase-a-contract-TEST"
        )
        selected_damage = analytics.query_rows(
            db, "damage_timeline_fact.sql", "phase-a-contract-TEST"
        )
        report = analytics.build_report(db, "phase-a-contract-TEST", FIXTURE)

    assert len(selected_frags) == 13
    assert len(selected_damage) == 15
    # The decoy damage row (5 HP, Allies 1 -> Axis 1) names another match as
    # its producer, so it stays out of this box score: the baseline's 1080.
    assert sum(p["damage_dealt"] for p in report["players"]) == 1080
    assert sum(p["damage_taken"] for p in report["players"]) == 1080
    reconciliation = [c for c in report["quality"]["checks"]
                      if c["code"] == "damage_reconciliation"]
    assert len(reconciliation) == 1, reconciliation
    assert reconciliation[0]["level"] == "WARN", reconciliation
    assert reconciliation[0]["evidence"]["cross_tagged_damage_rows"] == 1
    assert sum(row["half"] is None for row in selected_frags) == 1
    assert sum(row["half"] is None for row in selected_damage) == 1
    # Stock-event exploration never groups the NULL producer half. Timed
    # revenge sees the invalid row and suppresses inference.
    assert report["shadow_timelines"]["status"] == "available"
    revenge = report["shadow_timelines"]["revenge_analysis"]
    assert revenge["status"] == "insufficient_source_data"
    assert revenge["source_coverage"]["canonical_frag_source"][
        "rows_received"
    ] == 13
    assert revenge["source_coverage"]["canonical_frag_source"][
        "rows_with_usable_producer_clock"
    ] == 12

    explorations = report["shadow_explorations"]
    damage = explorations["damage_conversion"]
    assert damage["status"] == "insufficient_source_data"
    assert damage["source_coverage"]["damage"]["rows_received"] == 15
    # Two fixture rows are intentionally team/self damage; the third excluded
    # row is the producer-context mismatch inserted above.
    assert damage["source_coverage"]["damage"]["rows_usable"] == 12
    assert damage["source_coverage"]["damage"]["rows_excluded"] == 3
    assert damage["excluded_rows"]["malformed"] == 1
    assert damage["excluded_rows"]["self_or_team"] == 2
    assert damage["source_coverage"]["producer_frag_clock"][
        "rows_excluded"
    ] == 1
    assert damage["source_coverage"]["assist_context"]["rows_received"] == 3

    kat = explorations["life_kat"]
    assert kat["status"] == "available"
    assert kat["confidence"]["level"] == "low"
    assert kat["source_coverage"]["frags"]["rows_received"] == 13
    assert kat["source_coverage"]["frags"]["rows_excluded"] == 1
    assert kat["source_coverage"]["assists"]["rows_received"] == 3
    assert kat["boundary_coverage"]["death_frag_bijection_complete"] is True

    weapon = explorations["weapon_engagement"]
    assert weapon["status"] == "partial"
    assert weapon["confidence"]["level"] == "low"
    assert weapon["source_coverage"]["frags"][
        "producer_context_invalid_rows"
    ] == 1
    assert weapon["summary"]["kills_observed"] == 12
    _assert_no_raw_position_payload(report)


def test_replay_report_suppresses_time_normalized_metrics(tmp_path):
    with EphemeralMysql.start(parent=tmp_path) as db:
        analytics.load_fixture(db, FIXTURE)
        report = analytics.build_report(
            db, "phase-a-contract-TEST", FIXTURE, source_mode="replay"
        )

    assert report["quality"]["status"] == "WARN"
    assert report["temporal_metrics_valid"] is False
    assert report["shadow_timelines"]["status"] == "timed_metrics_suppressed"
    assert len(report["shadow_timelines"]["opening_duels"]) == 2
    assert all(player["damage_per_minute"] is None for player in report["players"])
    assert report["shadow_explorations"]["damage_conversion"][
        "status"
    ] == "timed_metrics_suppressed"
    assert report["shadow_explorations"]["objective_pressure"][
        "status"
    ] == "timed_metrics_suppressed"
    assert report["shadow_explorations"]["weapon_engagement"][
        "status"
    ] == "available"
    assert report["shadow_explorations"]["life_kat"][
        "status"
    ] == "timed_metrics_suppressed"
    assert any(check["code"] == "replay_timing_compressed"
               for check in report["quality"]["checks"])


def test_schema22_activation_authorization_uses_daemon_receipt_clock(tmp_path):
    """Producer and daemon clocks can straddle the persisted match second."""
    with EphemeralMysql.start(parent=tmp_path) as db:
        db.sql("""
CREATE TABLE ktp_matches (
  match_id VARCHAR(64) NOT NULL, half TINYINT NOT NULL,
  start_time DATETIME NOT NULL
);
CREATE TABLE ktp_capture_manifests (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  match_id VARCHAR(64) NOT NULL, half TINYINT NOT NULL,
  schema_version SMALLINT NOT NULL, capabilities TEXT NOT NULL,
  position_interval DECIMAL(5,2) NOT NULL,
  event_epoch BIGINT NOT NULL, created_at DATETIME NOT NULL
);
CREATE TABLE ktp_capture_health (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  match_id VARCHAR(64) NOT NULL, half TINYINT NOT NULL,
  event_type VARCHAR(32) NOT NULL,
  attempted BIGINT NOT NULL, enqueued BIGINT NOT NULL,
  dropped BIGINT NOT NULL, emitted BIGINT NOT NULL,
  daemon_received BIGINT NOT NULL, daemon_accepted BIGINT NOT NULL,
  daemon_rejected BIGINT NOT NULL, correlation_failure_count BIGINT NOT NULL,
  sequence_gap_count BIGINT NOT NULL,
  duplicate_or_reordered_count BIGINT NOT NULL
);
INSERT INTO ktp_matches VALUES
  ('receipt-clock-TEST',1,'2026-08-28 21:16:04');
INSERT INTO ktp_capture_manifests
  (match_id,half,schema_version,capabilities,position_interval,event_epoch,created_at)
VALUES
  ('receipt-clock-TEST',1,22,'objective_attempt,grenade_entity',2.00,
   UNIX_TIMESTAMP('2026-08-28 21:16:03'),'2026-08-28 21:16:04');
""")
        values = ",".join(
            "('receipt-clock-TEST',1," + analytics.sql_literal(event_type)
            + ",0,0,0,0,0,0,0,0,0,0)"
            for event_type in analytics.CAPTURE_EVENT_TYPES
        )
        db.sql("""
INSERT INTO ktp_capture_health
  (match_id,half,event_type,attempted,enqueued,dropped,emitted,
   daemon_received,daemon_accepted,daemon_rejected,
   correlation_failure_count,sequence_gap_count,
   duplicate_or_reordered_count)
VALUES """ + values)

        authorized = analytics.match_capture_authorization(
            db, "receipt-clock-TEST", capture_tables_available=True
        )
        db.sql("""
UPDATE ktp_capture_manifests
SET created_at='2026-08-28 21:16:08'
WHERE match_id='receipt-clock-TEST'
""")
        late = analytics.match_capture_authorization(
            db, "receipt-clock-TEST", capture_tables_available=True
        )

    assert authorized["authorized"] is True
    assert authorized["errors"] == []
    assert late["authorized"] is False
    assert any("activation receipt latency 4s" in error
               for error in late["errors"])


def test_capture_facts_exclude_warmup_bleed_at_half_start():
    """A capture completing in the same rounded second as the half's own
    start_time is warmup bleed-through (the daemon's round_live flag flips at
    KTP_MATCH_START, but a capture attempt begun a moment earlier in warmup
    can still complete just after) -- real captures need several seconds to
    complete and can never land here. Found auditing S10 day-1 production
    data 2026-09-13: 2 of 1,049 captures that day, 76 of ~4,700 since August.

    Every production query that reads ktp_flag_captures needs this guard --
    capture_credit_fact.sql and capture_event_fact.sql are checked fully
    here; cap_participation_fact.sql, objective_timeline_fact.sql,
    player_match_fact.sql, player_half_fact.sql, quality_inventory.sql and
    scripts/lane_b_match_report.py's own capture query carry the identical
    fix (same join, same predicate) but are not separately re-fixtured here
    -- most need a much larger table set (frags, damage, statsme, ...) just
    to parse.
    """
    with EphemeralMysql.start(parent=Path("/tmp")) as db:
        db.sql("""
CREATE TABLE ktp_matches (
  match_id VARCHAR(64) NOT NULL, half TINYINT NOT NULL,
  start_time DATETIME NOT NULL
);
CREATE TABLE ktp_match_players (
  match_id VARCHAR(64) NOT NULL, player_id INT NOT NULL,
  player_name VARCHAR(64) NOT NULL, team TINYINT NOT NULL,
  joined_at DATETIME NOT NULL
);
CREATE TABLE ktp_flag_captures (
  id INT AUTO_INCREMENT PRIMARY KEY, server_id INT NOT NULL DEFAULT 1,
  match_id VARCHAR(64), half TINYINT NOT NULL, player_id INT NOT NULL,
  team VARCHAR(16), flag_name VARCHAR(64), event_time DATETIME NOT NULL
);
INSERT INTO ktp_matches VALUES ('warmup-bleed-TEST', 1, '2026-09-13 15:00:00');
INSERT INTO ktp_match_players VALUES
  ('warmup-bleed-TEST', 1, 'leaker', 2, '2026-09-13 15:00:00'),
  ('warmup-bleed-TEST', 2, 'capper', 1, '2026-09-13 15:00:00');
INSERT INTO ktp_flag_captures (match_id, half, player_id, team, flag_name, event_time) VALUES
  ('warmup-bleed-TEST', 1, 1, 'Axis',   'MID', '2026-09-13 15:00:00'),
  ('warmup-bleed-TEST', 1, 2, 'Allies', 'MID', '2026-09-13 15:00:05');
""")
        credits = analytics.query_rows(db, "capture_credit_fact.sql", "warmup-bleed-TEST")
        events = analytics.query_rows(db, "capture_event_fact.sql", "warmup-bleed-TEST")
        participation = analytics.query_rows(
            db, "cap_participation_fact.sql", "warmup-bleed-TEST"
        )
        timeline = analytics.query_rows(
            db, "objective_timeline_fact.sql", "warmup-bleed-TEST"
        )

    assert [row["player_id"] for row in credits] == [2]
    assert len(events) == 1
    assert events[0]["credited_players"] == 1
    assert str(events[0]["event_time"]) == "2026-09-13 15:00:05"

    # A team of one, credited for the one real capture: 100% participation,
    # not diluted by the excluded warmup row.
    assert [row["player_id"] for row in participation] == [2]
    assert participation[0]["caps_participated"] == participation[0]["team_caps"] == "1"

    assert len(timeline) == 1
    assert str(timeline[0]["event_time"]) == "2026-09-13 15:00:05"
