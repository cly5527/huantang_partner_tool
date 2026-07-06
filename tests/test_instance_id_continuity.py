"""v2.9：按伙伴名称生成/续用个体 ID 的规则测试。"""

from __future__ import annotations

import unittest

from app.repository import allocate_instance_id, instance_ids_for_partner


class InstanceIdContinuityTests(unittest.TestCase):
    def test_ids_use_name_initials_and_increment_per_partner(self) -> None:
        rows = [
            {"name": "鬼磷火", "instance_id": "GLH-01"},
            {"name": "鬼磷火", "instance_id": "GLH-02"},
            {"name": "赤炼蛇", "instance_id": "CLS-01"},
        ]
        self.assertEqual(allocate_instance_id(rows, name="鬼磷火"), "GLH-03")
        self.assertEqual(allocate_instance_id(rows, name="赤炼蛇"), "CLS-02")

    def test_existing_ids_are_limited_to_same_partner_and_sorted(self) -> None:
        rows = [
            {"name": "鬼磷火", "instance_id": "GLH-02"},
            {"name": "鬼磷火", "instance_id": "GLH-01"},
            {"name": "赤炼蛇", "instance_id": "CLS-01"},
        ]
        self.assertEqual(instance_ids_for_partner(rows, "鬼磷火"), ["GLH-01", "GLH-02"])

    def test_legacy_allocation_without_name_still_works(self) -> None:
        rows = [{"name": "任意", "instance_id": "ID-0012"}]
        self.assertEqual(allocate_instance_id(rows), "ID-0013")


if __name__ == "__main__":
    unittest.main()
