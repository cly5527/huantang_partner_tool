import unittest

from app.calculator import evaluate_observation, infer_patterns, quality_multiplier
from app.constants import SEED_OBSERVATIONS
from app.repository import load_catalog


class QualityCalibrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog()

    def test_green_multiplier_is_fixed(self):
        self.assertAlmostEqual(quality_multiplier("绿"), 0.7000, places=4)

    def test_green_seed_records_are_verified(self):
        rows = [row for row in SEED_OBSERVATIONS if row["quality"] == "绿"]
        self.assertEqual(len(rows), 6)
        self.assertEqual(len({row["instance_id"] for row in rows}), 3)
        for row in rows:
            check = evaluate_observation(self.catalog, row)
            self.assertEqual(check.state, "exact")
            self.assertEqual(check.differences, {"hp": 0, "atk": 0, "spd": 0})

    def test_green_supports_direct_pattern_matching(self):
        row = next(item for item in SEED_OBSERVATIONS if item["name"] == "金花鼠" and item["level"] == 7)
        matches = infer_patterns(
            self.catalog, row["race"], row["quality"], row["level"],
            {"hp": row["hp"], "atk": row["atk"], "spd": row["spd"]},
        )
        self.assertEqual(matches[0].pattern, "H- / P+ / S")


if __name__ == "__main__":
    unittest.main()
