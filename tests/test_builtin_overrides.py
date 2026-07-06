import unittest

from app.repository import apply_builtin_overrides, update_builtin_partner


class BuiltinOverrideTests(unittest.TestCase):
    def test_builtin_fields_can_be_completed_and_cleared_without_touching_base(self):
        base = {
            "partners": [
                {"name": "测试内置", "id": "", "scene": "", "race": "", "level": "", "category": "", "mark": "", "note": ""}
            ],
            "growthRows": [],
        }
        overrides, changed = update_builtin_partner(
            {}, name="测试内置", partner_id="201", scene="新场景", race="雷", level="16",
            category="活动", mark=True, note="补充信息",
        )
        self.assertTrue(changed)
        view = apply_builtin_overrides(base, overrides)
        row = view["partners"][0]
        self.assertEqual(row["id"], "201")
        self.assertEqual(row["race"], "雷")
        self.assertEqual(row["source"], "builtin")
        # 原始底库对象不变。
        self.assertEqual(base["partners"][0]["id"], "")

        overrides, changed = update_builtin_partner(
            overrides, name="测试内置", partner_id="", scene="", race="", level="",
            category="", mark=False, note="",
        )
        self.assertTrue(changed)
        cleared = apply_builtin_overrides(base, overrides)["partners"][0]
        self.assertEqual(cleared["scene"], "")
        self.assertEqual(cleared["race"], "")


if __name__ == "__main__":
    unittest.main()
