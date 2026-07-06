import unittest

from app.calculator import infer_patterns, predict_stats, result_reference_levels
from app.repository import load_catalog


class GrowthRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog()

    def test_ghost_fire_yellow_and_purple(self):
        self.assertEqual(predict_stats(self.catalog, "火", "H+ / P / S-", "黄", 25), {"hp": 1600, "atk": 390, "spd": 235})
        self.assertEqual(predict_stats(self.catalog, "火", "H+ / P / S-", "紫", 25), {"hp": 1750, "atk": 425, "spd": 256})

    def test_red_snake_yellow_and_purple(self):
        self.assertEqual(predict_stats(self.catalog, "雷", "H- / P+ / S", "黄", 25), {"hp": 1390, "atk": 357, "spd": 295})
        self.assertEqual(predict_stats(self.catalog, "雷", "H- / P+ / S", "紫", 25), {"hp": 1519, "atk": 389, "spd": 322})

    def test_auto_pattern_identification(self):
        rows = infer_patterns(self.catalog, "雷", "黄", 25, {"hp": 1390, "atk": 357, "spd": 295})
        self.assertEqual(rows[0].pattern, "H- / P+ / S")

    def test_dynamic_reference_levels_use_true_midpoint(self):
        # Lv.11 到 Lv.25 的离散中点是 floor((11 + 25) / 2) = Lv.18，不再固定为 Lv.17。
        self.assertEqual(result_reference_levels(11), {"median": 18, "next": 12})
        self.assertEqual(result_reference_levels(17), {"median": 21, "next": 18})

    def test_reference_levels_avoid_duplicate_cap_rows(self):
        self.assertEqual(result_reference_levels(23), {"median": None, "next": 24})
        self.assertEqual(result_reference_levels(24), {"median": None, "next": None})
        self.assertEqual(result_reference_levels(25), {"median": None, "next": None})


if __name__ == "__main__":
    unittest.main()

class RaceNormalizationTests(unittest.TestCase):
    def test_unknown_race_is_normalized_to_unconfirmed(self):
        from app.calculator import normalize_race
        self.assertEqual(normalize_race("未确定"), "未确认")
        self.assertEqual(normalize_race("未确认"), "未确认")
