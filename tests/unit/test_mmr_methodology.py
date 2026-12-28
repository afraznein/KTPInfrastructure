"""The rating_methodology payload: the transparency document the website shows.

Its numbers must be the numbers the ratings actually use, so the tests pin
them to the source modules rather than to literals.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "mmr"))

PARAMS = {
    "method_version": "momentum_ledger_v1", "generated_at": "2026-09-19T00:00:00+00:00",
    "definitions": {"fallback": {"curves": "pooled", "scoring": {"cap": 1.0, "capout": 1.0}}},
    "corpus": {"halves": 174, "multikills": 1757},
    "rho": {"value": 0.324},
    "pooled": {"cap": {"A": 1.83, "lam": 0.106, "n_multikills": 1757, "t_half_s": 6.5}},
    "maps": {
        "dod_thunder2": {"halves": 72, "official_halves": 16, "multikills": 723, "caps": 887, "capouts": 21,
                         "curves": {"cap": {"A": 10.0, "lam": 0.25, "n_multikills": 723, "t_half_s": 2.8}},
                         "scoring": {"coef": {"cap": 2.8, "hold3": 0.06, "hold4": 0.33, "capout": 18.3},
                                     "r2": 0.887, "n_team_halves": 32}},
        "dod_armory_b6": {"halves": 2, "official_halves": 0, "multikills": 9, "caps": 20, "capouts": 0,
                          "curves": None, "scoring": None},
    },
}


S10_START = "2026-09-13"
S10 = {"number": 10, "starts_on": S10_START}
S11 = {"number": 11, "starts_on": "2027-02-14"}


def build(**kwargs):
    import methodology as X
    kwargs.setdefault("season", S10)
    return X.build(PARAMS, generated_at="2026-09-19T12:00:00+00:00", **kwargs)


class Contract(unittest.TestCase):
    def test_kind_and_sections(self):
        p = build()
        self.assertEqual(p["kind"], "rating_methodology")
        for section in ("ktpr_v2", "mmr", "momentum"):
            self.assertIn("what", p[section])
        self.assertTrue(p["provisional"])

    def test_a_fitted_map_carries_its_values_sample_and_fit_quality(self):
        m = build()["momentum"]["maps"]["dod_thunder2"]
        self.assertEqual(m["sample"]["official_halves"], 16)
        self.assertEqual(m["momentum_curves"]["cap"]["t_half_s"], 2.8)
        self.assertEqual(m["scoring"]["r2"], 0.887)
        self.assertEqual(m["scoring"]["n_team_halves"], 32)

    def test_a_thin_map_says_what_it_falls_back_to(self):
        m = build()["momentum"]["maps"]["dod_armory_b6"]
        self.assertEqual(m["momentum_curves"], {"uses": "pooled"})
        self.assertEqual(m["scoring"]["uses"], "fallback")
        self.assertEqual(m["scoring"]["fallback"], {"cap": 1.0, "capout": 1.0})

    def test_version_history_is_empty_rather_than_absent_before_any_run(self):
        self.assertEqual(build()["version_history"], [])

    def test_carries_the_columns_the_aggregate_insert_needs(self):
        p = build()
        self.assertIsInstance(p["source_report_count"], int)
        self.assertIsInstance(p["report_schema_version"], int)


# Copied verbatim from the week-2 run's own weekly_summary.json artifact
# (run 35641684672). run_weekly writes strftime("%Y-%m-%d %H:%M UTC"), NOT
# ISO 8601 -- the first cut of this feature parsed only ISO and so emitted an
# empty history against every real summary while invented-ISO tests passed.
WK2 = {"generated_at": "2026-09-21 18:57 UTC", "completed_matches": 16,
       "accuracy": 0.562, "log_loss": 0.6908, "upsets": 0,
       "headline": "16 matches rated, 56% accuracy"}


class VersionHistory(unittest.TestCase):
    """How the ratings have improved as data landed -- drew's transparency call
    2026-09-23: a reader should see the trend, not just today's numbers."""

    def setUp(self):
        import methodology as X
        self.X = X

    def test_a_weeks_row_carries_its_accuracy_sample_and_date(self):
        row = self.X.week_entry(WK2, S10_START)
        self.assertEqual(row["week"], 2)
        self.assertEqual(row["date"], "2026-09-21")
        self.assertEqual(row["accuracy_pct"], 56.2)
        self.assertEqual(row["completed_matches"], 16)
        self.assertEqual(row["upsets_pct"], 0.0)
        self.assertEqual(row["log_loss"], 0.6908)

    def test_the_production_timestamp_format_parses(self):
        """run_weekly writes a DISPLAY timestamp, not ISO 8601.

        These three strings are copied from the weekly_summary.json artifacts of
        runs 35045720142, 35641684672 and 35729323529. Parsing only ISO here is
        what made the first cut of this feature publish an empty history on every
        real run with a green job, so the real shape is pinned, not assumed.
        """
        self.assertEqual(self.X.week_of("2026-09-16 01:51 UTC", S10_START), 1)
        self.assertEqual(self.X.week_of("2026-09-21 18:57 UTC", S10_START), 2)
        self.assertEqual(self.X.week_of("2026-09-22 12:47 UTC", S10_START), 2)
        self.assertEqual(self.X.as_date("2026-09-21 18:57 UTC").isoformat(), "2026-09-21")

    def test_the_week_comes_from_the_runs_own_timestamp(self):
        # Season starts 2026-09-13, so the 13th is week 1 and the 20th week 2.
        # ISO stays accepted -- report_service and any future producer may use it.
        self.assertEqual(self.X.week_of("2026-09-13T00:00:00+00:00", S10_START), 1)
        self.assertEqual(self.X.week_of("2026-09-19T23:59:00+00:00", S10_START), 1)
        self.assertEqual(self.X.week_of("2026-09-20T00:00:00+00:00", S10_START), 2)
        self.assertEqual(self.X.week_of("2026-09-28T14:00:00+00:00", S10_START), 3)
        self.assertEqual(self.X.week_of("2026-09-13", S10_START), 1)

    def test_a_week_with_nothing_rated_is_not_a_zero_percent_row(self):
        # The pre-season run writes a summary with no matches; a 0% row there
        # would read as the ratings having got worse.
        self.assertIsNone(self.X.week_entry(
            {"generated_at": "2026-09-14T14:00:00+00:00", "completed_matches": 0,
             "headline": "No completed matches yet"}, S10_START))

    def test_an_unreadable_summary_drops_its_row_rather_than_failing_the_run(self):
        self.assertIsNone(self.X.week_entry({"completed_matches": 16}, S10_START))
        self.assertIsNone(self.X.week_entry(None, S10_START))
        self.assertIsNone(self.X.week_of("not a date", S10_START))

    def test_weeks_accumulate_oldest_first(self):
        p = build(summary=WK2, prior_history=[{"week": 1, "date": "2026-09-14",
                                              "accuracy_pct": 44.4, "completed_matches": 9}])
        self.assertEqual([r["week"] for r in p["version_history"]], [1, 2])
        self.assertEqual(p["version_history"][0]["accuracy_pct"], 44.4)
        self.assertEqual(p["version_history"][1]["accuracy_pct"], 56.2)

    def test_a_rerun_of_a_week_replaces_that_row_instead_of_appending_a_second(self):
        # Every value is refit on the whole corpus each run, so the newer row is
        # the truth about that week; two rows for week 2 would read as progress.
        stale = {"week": 2, "date": "2026-09-21", "accuracy_pct": 50.0, "completed_matches": 14}
        p = build(summary=WK2, prior_history=[stale])
        self.assertEqual([r["week"] for r in p["version_history"]], [2])
        self.assertEqual(p["version_history"][0]["accuracy_pct"], 56.2)

    def test_prior_history_comes_from_the_last_published_payload(self):
        import json as J
        import tempfile
        from pathlib import Path as P
        d = P(tempfile.mkdtemp())
        (d / "payload.json").write_text(J.dumps(
            {"kind": "rating_methodology", "version_history": [{"week": 1, "accuracy_pct": 44.4}]}),
            encoding="utf-8")
        self.assertEqual(self.X.load_prior_history(d / "payload.json"),
                         [{"week": 1, "accuracy_pct": 44.4}])

    def test_a_missing_or_corrupt_prior_payload_starts_the_history_over_quietly(self):
        import tempfile
        from pathlib import Path as P
        d = P(tempfile.mkdtemp())
        self.assertEqual(self.X.load_prior_history(d / "absent.json"), [])
        (d / "junk.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self.X.load_prior_history(d / "junk.json"), [])

    def test_a_publish_that_would_drop_a_published_week_is_caught(self):
        """The guard the weekly workflow runs before overwriting the data branch.

        A transient clone failure in the restore step is indistinguishable from
        "mmr-ratings does not exist yet", and both leave the run with no prior
        history -- so the publish would quietly replace the season with one week.
        """
        published = [{"week": 1, "accuracy_pct": 55.6}, {"week": 2, "accuracy_pct": 56.2}]
        # The restore failed, so this run only knows about week 3.
        self.assertEqual(self.X.weeks_lost([{"week": 3}], published), [1, 2])
        # A normal week appends and loses nothing.
        self.assertEqual(self.X.weeks_lost(published + [{"week": 3}], published), [])
        # A re-run that republishes the same weeks loses nothing.
        self.assertEqual(self.X.weeks_lost(published, published), [])
        # Counted as sets: losing week 1 while gaining week 3 keeps the length.
        self.assertEqual(self.X.weeks_lost([{"week": 2}, {"week": 3}], published), [1])
        # Nothing published yet -- the first run cannot lose anything.
        self.assertEqual(self.X.weeks_lost([{"week": 1}], []), [])
        self.assertEqual(self.X.weeks_lost([], None), [])
        # A malformed row is not mistaken for a week.
        self.assertEqual(self.X.weeks_lost([], [{"accuracy_pct": 50.0}, "junk"]), [])

    def test_the_guard_runs_as_the_workflow_invokes_it(self):
        """The workflow calls `python methodology.py <new> <published>`.

        Exercised as a subprocess, not just as a function: the previous two
        failures in this feature both passed their unit tests and broke at the
        seam between a caller and what it called.
        """
        import subprocess
        import tempfile
        from pathlib import Path as P
        d = P(tempfile.mkdtemp())

        def payload(p, weeks):
            (d / p).write_text(json.dumps(
                {"kind": "rating_methodology",
                 "version_history": [{"week": w} for w in weeks]}), encoding="utf-8")
            return str(d / p)

        script = str(P(__file__).resolve().parents[2] / "scripts" / "mmr" / "methodology.py")
        published = payload("old.json", [1, 2])

        ok = subprocess.run([sys.executable, script, payload("new_ok.json", [1, 2, 3]), published],
                            capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn("3 week(s), none lost", ok.stdout)

        bad = subprocess.run([sys.executable, script, payload("new_bad.json", [3]), published],
                             capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0, "a lossy publish was allowed")
        self.assertIn("::error::", bad.stderr)
        self.assertIn("[1, 2]", bad.stderr)

    def test_history_carries_no_player_rows_either(self):
        body = json.dumps(build(summary=WK2))
        for k in ("players", "player_id", "steam_id", "alias"):
            self.assertNotIn(f'"{k}"', body)


class SeasonFromTheSeasonRow(unittest.TestCase):
    """Week numbers count from the season being computed, read from ktp.season, never a constant."""

    ROWS = [
        {"number": 9, "state": "archived", "starts_on": "2026-02-15"},
        {"number": 10, "state": "archived", "starts_on": "2026-09-13"},
    ]

    def setUp(self):
        import methodology as X
        from datetime import date
        self.X = X
        self.date = date

    def resolve(self, rows, day, number=None):
        return self.X.resolve_season(rows, self.date.fromisoformat(day), number)

    def test_the_live_season_wins(self):
        rows = self.ROWS + [{"number": 11, "state": "live", "starts_on": "2027-02-14"}]
        self.assertEqual(self.resolve(rows, "2027-03-01"), S11)

    def test_playoffs_count_as_being_played(self):
        rows = self.ROWS + [{"number": 11, "state": "playoffs", "starts_on": "2027-02-14"}]
        self.assertEqual(self.resolve(rows, "2027-05-01")["number"], 11)

    def test_between_seasons_the_newest_started_season(self):
        rows = self.ROWS + [{"number": 11, "state": "setup", "starts_on": None}]
        self.assertEqual(self.resolve(rows, "2026-12-20"), S10)

    def test_a_scheduled_season_that_has_not_started_is_not_used(self):
        rows = self.ROWS + [{"number": 11, "state": "registration", "starts_on": "2027-02-14"}]
        self.assertEqual(self.resolve(rows, "2027-01-10"), S10)

    def test_a_live_season_without_a_start_fails_rather_than_counting_from_the_last(self):
        rows = self.ROWS + [{"number": 11, "state": "live", "starts_on": None}]
        with self.assertRaises(self.X.SeasonUnresolved):
            self.resolve(rows, "2027-03-01")

    def test_a_live_season_starting_after_the_run_fails(self):
        rows = self.ROWS + [{"number": 11, "state": "live", "starts_on": "2027-02-14"}]
        with self.assertRaises(self.X.SeasonUnresolved):
            self.resolve(rows, "2027-01-01")

    def test_two_live_seasons_fail(self):
        rows = [{"number": 10, "state": "live", "starts_on": "2026-09-13"},
                {"number": 11, "state": "live", "starts_on": "2027-02-14"}]
        with self.assertRaises(self.X.SeasonUnresolved):
            self.resolve(rows, "2027-03-01")

    def test_no_season_started_fails(self):
        with self.assertRaises(self.X.SeasonUnresolved):
            self.resolve(self.ROWS, "2025-01-01")
        with self.assertRaises(self.X.SeasonUnresolved):
            self.resolve([], "2027-03-01")

    def test_an_explicit_season_is_used_and_must_exist_with_a_start(self):
        self.assertEqual(self.resolve(self.ROWS, "2027-03-01", number=10), S10)
        with self.assertRaises(self.X.SeasonUnresolved):
            self.resolve(self.ROWS, "2027-03-01", number=12)
        with self.assertRaises(self.X.SeasonUnresolved):
            self.resolve(self.ROWS + [{"number": 11, "state": "setup", "starts_on": None}],
                         "2027-03-01", number=11)

    def test_the_next_seasons_weeks_count_from_its_own_start(self):
        self.assertEqual(self.X.week_of("2027-02-14 18:00 UTC", S11["starts_on"]), 1)
        self.assertEqual(self.X.week_of("2027-02-22 18:00 UTC", S11["starts_on"]), 2)
        self.assertIsNone(self.X.week_of("2027-02-01 18:00 UTC", S11["starts_on"]))

    def test_build_without_a_season_fails(self):
        with self.assertRaises(self.X.SeasonUnresolved):
            build(season=None)
        with self.assertRaises(self.X.SeasonUnresolved):
            build(season={"number": 11, "starts_on": None})

    def test_the_payload_names_its_season(self):
        self.assertEqual(build(season=S11)["season"], S11)


class HistoryAcrossSeasons(unittest.TestCase):
    """A new season's weeks restart at 1, so the last season's rows must not merge into them."""

    S10_ROWS = [{"week": 1, "date": "2026-09-14", "accuracy_pct": 44.4},
                {"week": 2, "date": "2026-09-21", "accuracy_pct": 56.2}]
    S11_WK1 = {"generated_at": "2027-02-15 18:00 UTC", "completed_matches": 8,
               "accuracy": 0.5, "upsets": 1, "headline": "8 matches rated"}

    def setUp(self):
        import methodology as X
        self.X = X

    def test_a_prior_payload_from_the_last_season_contributes_nothing(self):
        p = build(season=S11, summary=self.S11_WK1, prior_history=self.S10_ROWS,
                  prior_season=S10)
        self.assertEqual([(r["week"], r["date"]) for r in p["version_history"]],
                         [(1, "2027-02-15")])

    def test_a_prior_payload_from_this_season_carries_forward(self):
        p = build(season=S10, summary=WK2, prior_history=self.S10_ROWS[:1], prior_season=S10)
        self.assertEqual([r["week"] for r in p["version_history"]], [1, 2])

    def test_an_unlabelled_prior_payload_keeps_only_rows_dated_in_this_season(self):
        p = build(season=S11, summary=self.S11_WK1, prior_history=self.S10_ROWS)
        self.assertEqual([r["date"] for r in p["version_history"]], ["2027-02-15"])
        p = build(season=S10, summary=WK2, prior_history=self.S10_ROWS[:1])
        self.assertEqual([r["week"] for r in p["version_history"]], [1, 2])

    def _payloads(self, new, old):
        import tempfile
        from pathlib import Path as P
        d = P(tempfile.mkdtemp())
        (d / "new.json").write_text(json.dumps(new), encoding="utf-8")
        (d / "old.json").write_text(json.dumps(old), encoding="utf-8")
        return str(d / "new.json"), str(d / "old.json")

    def test_the_publish_guard_lets_a_new_season_start_its_own_history(self):
        new, old = self._payloads(
            {"season": S11, "version_history": [{"week": 1, "date": "2027-02-15"}]},
            {"season": S10, "version_history": self.S10_ROWS})
        ok, msg = self.X.publish_check(new, old)
        self.assertTrue(ok, msg)
        self.assertIn("season 11 replaces season 10", msg)

    def test_the_publish_guard_against_an_unlabelled_branch_payload(self):
        new, old = self._payloads(
            {"season": S11, "version_history": [{"week": 1, "date": "2027-02-15"}]},
            {"version_history": self.S10_ROWS})
        self.assertTrue(self.X.publish_check(new, old)[0])
        new, old = self._payloads(
            {"season": S10, "version_history": [{"week": 3, "date": "2026-09-28"}]},
            {"version_history": self.S10_ROWS})
        ok, msg = self.X.publish_check(new, old)
        self.assertFalse(ok)
        self.assertIn("[1, 2]", msg)

    def test_the_publish_guard_still_protects_this_seasons_weeks(self):
        new, old = self._payloads(
            {"season": S11, "version_history": [{"week": 3, "date": "2027-03-01"}]},
            {"season": S11, "version_history": [{"week": 1, "date": "2027-02-15"},
                                                {"week": 2, "date": "2027-02-22"}]})
        ok, msg = self.X.publish_check(new, old)
        self.assertFalse(ok)
        self.assertIn("[1, 2]", msg)


class PinnedToSource(unittest.TestCase):
    """If someone changes a weight in the code, this document follows."""

    def test_ktpr_weights_are_the_config_defaults(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
        from ktpr_v2 import KtprV2Config
        cfg = KtprV2Config()
        w = {c["name"]: c["weight"] for c in build()["ktpr_v2"]["components"]}
        self.assertEqual(w, {"swing": cfg.swing_weight, "kast_f": cfg.kast_weight,
                             "output": cfg.output_weight, "multikill": cfg.multikill_weight})

    def test_mmr_values_are_the_ladders(self):
        import ladder
        import mmr_payload as MMRP
        import performance as PF
        m = build()["mmr"]
        self.assertEqual(m["prediction"]["rating_model"]["k"], ladder.EVIDENCE_K)
        self.assertEqual(m["prediction"]["k"],
                         {"established": ladder.PREDICTION_ELO["k"],
                          "provisional": ladder.PREDICTION_ELO["k_provisional"],
                          "provisional_matches": ladder.PREDICTION_ELO["provisional_games"]})
        self.assertEqual(m["prediction"]["initial"], ladder.prediction_model().r[0])
        self.assertEqual(m["min_matches"], MMRP.MIN_MATCHES_FOR_DISPLAY)
        self.assertEqual(m["performance_weighting"]["strength"], PF.DEFAULT_STRENGTH)
        self.assertFalse(m["performance_weighting"]["enabled"])

    def test_performance_weighting_reports_what_the_run_did(self):
        self.assertTrue(build(performance_enabled=True)["mmr"]["performance_weighting"]["enabled"])

    def test_display_scale_matches_the_dto(self):
        d = build()["ktpr_v2"]["display"]
        self.assertEqual((d["floor"], d["center"], d["scale"]), (50, 100, 15))
        self.assertIn("max(50, 100 + 15", d["equation"])


class PassesThePublishGate(unittest.TestCase):
    """`validate_for_import` is NOT the gate that decides publication.

    There are two, and the payload has to satisfy both. `import-mmr` runs
    `methodology_schema.validate_for_import` (player-shaped keys). `report_sync`
    then runs `analytics_report_dto.assert_sanitized`, which rejects any key
    CONTAINING one of `FORBIDDEN_KEY_PARTS` as a substring, and fails the whole
    sync run -- match reports included -- when one does.

    Nothing tested the second gate, so `rating_methodology` shipped in #495 with
    a `half_life_s` key that `life_` matched. It could never have synced. The
    defect only surfaced on 2026-09-29 when the payload was first imported for
    real, and it then failed ktp-reports.service every 15 minutes until the row
    was removed by hand. Hence this test, against the REAL fitted params rather
    than the toy fixture above -- the toy fixture would not have caught it.
    """

    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

    def test_the_payload_built_from_the_real_params_survives_report_sync(self):
        import methodology as X
        from analytics_report_dto import assert_sanitized
        doc = X.build(X.load_params(), generated_at="2026-09-29T00:00:00+00:00", season=S10,
                      summary=WK2, prior_history=[{"week": 1, "accuracy_pct": 44.4}])
        assert_sanitized(doc)          # raises ValueError naming the key and path

    def test_the_toy_fixture_payload_survives_it_too(self):
        from analytics_report_dto import assert_sanitized
        assert_sanitized(build(summary=WK2))

    def test_the_gate_is_a_substring_match_which_is_the_trap(self):
        # Named keys that read as innocuous but are rejected, so the next person
        # renaming a field can see the shape of the rule rather than rediscover it.
        from analytics_report_dto import FORBIDDEN_KEY_PARTS, assert_sanitized
        self.assertIn("life_", FORBIDDEN_KEY_PARTS)
        for doomed in ("half_life_s", "halflife_s", "decay_life_seconds"):
            with self.assertRaises(ValueError):
                assert_sanitized({"momentum": {"cap": {doomed: 1.0}}})
        # `t_half_s` is what the curves actually use, and it is clean.
        assert_sanitized({"momentum": {"cap": {"t_half_s": 1.0}}})


class Privacy(unittest.TestCase):
    def test_no_player_shaped_keys_anywhere(self):
        body = json.dumps(build())
        for k in ("players", "player_id", "steam_id", "alias"):
            self.assertNotIn(f'"{k}"', body)


class ImportGuards(unittest.TestCase):
    def setUp(self):
        import methodology as X
        self.X = X
        self.good = build()

    def test_a_well_formed_payload_passes(self):
        self.assertEqual(self.X.validate_for_import(self.good), [])

    def test_the_wrong_kind_is_refused(self):
        self.assertTrue(self.X.validate_for_import({**self.good, "kind": "mmr_openskill"}))

    def test_a_missing_section_is_refused(self):
        bad = dict(self.good); del bad["mmr"]
        self.assertIn("missing section 'mmr'", " ".join(self.X.validate_for_import(bad)))

    def test_player_rows_are_refused_even_here(self):
        bad = {**self.good, "players": [{"name": "x"}]}
        self.assertIn("about nobody", " ".join(self.X.validate_for_import(bad)))

    def test_a_non_object_is_refused_rather_than_crashing(self):
        self.assertTrue(self.X.validate_for_import(None))


if __name__ == "__main__":
    unittest.main()
