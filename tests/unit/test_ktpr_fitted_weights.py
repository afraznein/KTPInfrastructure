"""KTPR v2 definition 3: the weights are fitted, and two of them are zero.

A zero-weight component is still measured and published, so a refit can bring
it back, but it must not move the rating.
"""
import unittest

from scripts.ktpr_v2 import KtprV2Config, build_ktpr_v2_shadow


def players(multikills, with_output=True):
    rows = []
    for i, fast_2k in enumerate(multikills):
        row = {"player_id": i, "player_name_at_match": f"p{i}",
               "team": 1 + i % 2, "fast_2k": fast_2k, "fast_3k": 0,
               "fast_4k_plus": 0}
        if with_output:
            row.update(damage_per_life=100.0 + 10 * i, kd_ratio=1.0)
        rows.append(row)
    return rows


def kast_rows(values):
    return [{"player_id": i, "kast_f": v} for i, v in enumerate(values)]


def swing_rows(values):
    return [{"player_id": i, "attributed_swing": v}
            for i, v in enumerate(values)]


SWING = [3.0, 1.0, -1.0, -3.0]


def ratings(envelope):
    return {p["player_id"]: p["rating"] for p in envelope["players"]}


class FittedWeights(unittest.TestCase):
    def test_published_weights_are_the_fit(self):
        block = build_ktpr_v2_shadow(players([4, 2, 1, 0]), None, swing_rows(SWING))
        self.assertEqual(block["definition_version"], 3)
        self.assertEqual(block["calibration"], "fitted_to_map_result")
        self.assertEqual(
            {k: block["parameters"][k] for k in
             ("swing_weight", "kast_weight", "output_weight", "multikill_weight")},
            {"swing_weight": 0.55, "kast_weight": 0.0,
             "output_weight": 0.45, "multikill_weight": 0.0})

    def test_zero_weight_components_are_published_and_do_not_rate(self):
        one = build_ktpr_v2_shadow(players([4, 2, 1, 0]),
                                   kast_rows([0.9, 0.5, 0.4, 0.1]), swing_rows(SWING))
        other = build_ktpr_v2_shadow(players([0, 1, 2, 4]),
                                     kast_rows([0.1, 0.4, 0.5, 0.9]), swing_rows(SWING))
        self.assertEqual(one["components_used"],
                         ["kast_f", "multikill", "output", "swing"])
        self.assertNotEqual(one["players"][0]["components"]["multikill"],
                            other["players"][0]["components"]["multikill"])
        self.assertEqual(ratings(one), ratings(other))

    def test_only_zero_weight_sources_is_no_rating(self):
        block = build_ktpr_v2_shadow(players([4, 2, 1, 0], with_output=False),
                                     kast_rows([0.9, 0.5, 0.4, 0.1]), None)
        self.assertEqual(block["status"], "unavailable")
        self.assertEqual(block["players"], [])

    def test_a_weight_can_be_brought_back(self):
        config = KtprV2Config(multikill_weight=0.1)
        one = build_ktpr_v2_shadow(players([4, 2, 1, 0]), None, swing_rows(SWING), config)
        other = build_ktpr_v2_shadow(players([0, 1, 2, 4]), None, swing_rows(SWING), config)
        self.assertNotEqual(ratings(one), ratings(other))


if __name__ == "__main__":
    unittest.main()
