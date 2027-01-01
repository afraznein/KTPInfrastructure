"""The Elo makes the published predictions; OpenSkill makes the ratings.

`openskill` importorskips -- run_weekly imports ladder, which needs it.
"""
import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "mmr"))

ROSTERS = [([1, 2, 3], [4, 5, 6]), ([1, 5, 6], [4, 2, 3]), ([1, 4, 3], [2, 5, 6])]


def matches(n=24):
    return [dict(match_id=i, when=f"2026-01-{i + 1:02d}", home_team="h", away_team="a",
                 division="Gold", t1=list(a), t2=list(b), y=1.0 if i % 3 else 0.0,
                 home_score=1, away_score=0, margin=1)
            for i in range(n) for a, b in [ROSTERS[i % 3]]]


@unittest.skipIf(importlib.util.find_spec("openskill") is None, "openskill not installed")
class PredictionChampion(unittest.TestCase):
    def test_the_champion_row_is_the_prediction_model(self):
        import ladder as L
        from run_weekly import CHAMPION, RATING_MODEL, WALK_FORWARD_BURN_IN, _per_match_ll, challengers
        table = {r["name"]: r for r in challengers(matches(), 0)}
        self.assertIn(RATING_MODEL, table)
        model, preds, ys = L.prediction_model(), [], []
        for i, m in enumerate(matches()):
            if i >= WALK_FORWARD_BURN_IN:
                preds.append(model.predict(m["t1"], m["t2"]))
                ys.append(m["y"])
            model.update(m["t1"], m["t2"], m["y"])
        self.assertEqual(table[CHAMPION]["ll_series"], _per_match_ll(preds, ys))
        self.assertNotEqual(table[CHAMPION]["ll_series"], table[RATING_MODEL]["ll_series"])

    def test_run_scores_the_prediction_model_undamped(self):
        import ladder as L
        from run_weekly import run
        _, rows, metrics = run(matches(), L.prediction_model)
        self.assertEqual(metrics["n"], 24)
        self.assertEqual(rows[0]["p_home"], 0.5)
        self.assertTrue(all(r["evidence"] is None and r["p_raw"] == r["p_home"] for r in rows))
        self.assertNotEqual([r["p_home"] for r in rows],
                            [r["p_home"] for r in run(matches(), L.OpenSkill)[1]])

    def test_upsets_are_counted_against_the_confident_calls(self):
        from run_weekly import CONFIDENT_MISS, confident_calls
        self.assertEqual(CONFIDENT_MISS, 0.70)
        rows = [dict(p_home=0.72, y=1.0), dict(p_home=0.72, y=0.0), dict(p_home=0.28, y=0.0),
                dict(p_home=0.28, y=1.0), dict(p_home=0.70, y=0.0), dict(p_home=0.5, y=1.0)]
        calls, misses = confident_calls(rows)
        self.assertEqual(calls, rows[:4])               # exactly 70% is not a confident call
        self.assertEqual(misses, [rows[1], rows[3]])

    def test_the_history_row_carries_the_confident_calls_only_when_they_were_counted(self):
        import methodology as METH
        week = dict(generated_at="2026-09-21 14:00 UTC", completed_matches=8, accuracy=0.5,
                    log_loss=0.69, upsets=0)
        self.assertNotIn("confident_calls", METH.week_entry(week, "2026-09-13"))
        counted = METH.week_entry({**week, "confident_calls": 0}, "2026-09-13")
        self.assertEqual((counted["confident_calls"], counted["upsets"]), (0, 0))

    def test_the_history_row_names_the_model_that_scored_the_week(self):
        import methodology as METH
        week = dict(generated_at="2026-09-21 14:00 UTC", completed_matches=8, accuracy=0.5,
                    log_loss=0.69, upsets=0)
        self.assertNotIn("prediction_model", METH.week_entry(week, "2026-09-13"))
        named = METH.week_entry({**week, "prediction_model": "elo"}, "2026-09-13")
        self.assertEqual(named["prediction_model"], "elo")


if __name__ == "__main__":
    unittest.main()
