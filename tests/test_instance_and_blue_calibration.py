import unittest

from app.calculator import evaluate_observation, infer_patterns, normalize_quality, quality_multiplier
from app.constants import SEED_OBSERVATIONS
from app.repository import allocate_instance_id, load_catalog


class InstanceAndBlueCalibrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog()

    def test_instance_id_is_allocated_sequentially(self):
        rows = [{"instance_id": "ID-0003"}, {"instance_id": "ID-0011"}, {"instance_id": "内测-GLH-01"}]
        self.assertEqual(allocate_instance_id(rows), "ID-0012")

    def test_legacy_yellow_alias_normalizes_to_orange(self):
        self.assertEqual(normalize_quality("黄"), "橙")
        self.assertEqual(normalize_quality("橙"), "橙")

    def test_blue_multiplier_is_fixed_and_seed_records_are_verified(self):
        self.assertAlmostEqual(quality_multiplier("蓝"), 0.8500, places=4)
        blue_rows = [row for row in SEED_OBSERVATIONS if row["quality"] == "蓝"]
        self.assertEqual(len(blue_rows), 6)
        self.assertEqual(len({row["instance_id"] for row in blue_rows}), 2)
        for row in blue_rows:
            check = evaluate_observation(self.catalog, row)
            self.assertEqual(check.state, "exact")

    def test_blue_supports_direct_pattern_matching(self):
        row = next(item for item in SEED_OBSERVATIONS if item["name"] == "小武士" and item["level"] == 7)
        matches = infer_patterns(
            self.catalog, row["race"], row["quality"], row["level"],
            {"hp": row["hp"], "atk": row["atk"], "spd": row["spd"]},
        )
        self.assertEqual(matches[0].pattern, "H- / P / S+")


if __name__ == "__main__":
    unittest.main()
