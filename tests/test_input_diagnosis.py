import unittest

from app.calculator import diagnose_input, infer_patterns
from app.repository import load_catalog


class InputDiagnosisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog()

    def test_exact_input_is_highly_matched(self):
        actual = {"hp": 1390, "atk": 357, "spd": 295}
        matches = infer_patterns(self.catalog, "雷", "黄", 25, actual)
        diagnosis = diagnose_input(self.catalog, "雷", "黄", 25, actual, matches)
        self.assertEqual(matches[0].pattern, "H- / P+ / S")
        self.assertEqual(diagnosis.grade, "exact")

    def test_wrong_level_produces_level_hint(self):
        # 赤炼蛇黄心 25 级面板，却故意填成 24 级。
        actual = {"hp": 1390, "atk": 357, "spd": 295}
        matches = infer_patterns(self.catalog, "雷", "黄", 24, actual)
        diagnosis = diagnose_input(self.catalog, "雷", "黄", 24, actual, matches)
        self.assertEqual(diagnosis.grade, "level")
        self.assertEqual(diagnosis.level_hint, 25)
        self.assertEqual(diagnosis.level_hint_pattern, "H- / P+ / S")

    def test_wrong_stat_is_flagged_for_review(self):
        actual = {"hp": 1390, "atk": 390, "spd": 295}
        matches = infer_patterns(self.catalog, "雷", "黄", 25, actual)
        diagnosis = diagnose_input(self.catalog, "雷", "黄", 25, actual, matches)
        self.assertIn(diagnosis.grade, {"attention", "warning"})

    def test_small_difference_is_within_allowed_range(self):
        actual = {"hp": 1392, "atk": 357, "spd": 295}
        matches = infer_patterns(self.catalog, "雷", "黄", 25, actual)
        diagnosis = diagnose_input(self.catalog, "雷", "黄", 25, actual, matches)
        self.assertEqual(diagnosis.grade, "allowed")

    def test_medium_difference_needs_attention(self):
        actual = {"hp": 1394, "atk": 357, "spd": 295}
        matches = infer_patterns(self.catalog, "雷", "黄", 25, actual)
        diagnosis = diagnose_input(self.catalog, "雷", "黄", 25, actual, matches)
        self.assertEqual(diagnosis.grade, "attention")


if __name__ == "__main__":
    unittest.main()
