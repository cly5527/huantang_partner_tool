import unittest

from app.repository import apply_builtin_overrides, update_builtin_partner


class BuiltinEmptyOnlyTests(unittest.TestCase):
    def test_only_originally_empty_fields_receive_overrides(self):
        base = {
            "partners": [{
                "name": "锁定测试",
                "id": "17",
                "scene": "长安",
                "race": "火",
                "level": "25",
                "category": "野外",
                "mark": "",
                "note": "内置备注",
            }],
            "growthRows": [],
        }
        overrides, changed = update_builtin_partner(
            {},
            name="锁定测试",
            partner_id="999",
            scene="错误场景",
            race="雷",
            level="1",
            category="活动",
            mark=True,
            note="错误备注",
            editable_fields=set(),
        )
        self.assertFalse(changed)
        view = apply_builtin_overrides(base, overrides)
        row = view["partners"][0]
        self.assertEqual(row["id"], "17")
        self.assertEqual(row["scene"], "长安")
        self.assertEqual(row["race"], "火")
        self.assertEqual(row["mark"], "")

    def test_originally_empty_fields_can_be_completed_and_reedited(self):
        base = {
            "partners": [{
                "name": "补全测试",
                "id": "",
                "scene": "",
                "race": "",
                "level": "",
                "category": "",
                "mark": "",
                "note": "",
            }],
            "growthRows": [],
        }
        allowed = {"id", "scene", "race", "level", "category", "note"}
        overrides, changed = update_builtin_partner(
            {},
            name="补全测试",
            partner_id="301",
            scene="新场景",
            race="雷",
            level="18",
            category="活动",
            mark=True,
            note="补充备注",
            editable_fields=allowed,
        )
        self.assertTrue(changed)
        row = apply_builtin_overrides(base, overrides)["partners"][0]
        self.assertEqual(row["id"], "301")
        self.assertEqual(row["race"], "雷")
        self.assertEqual(row["mark"], "")

        overrides, changed = update_builtin_partner(
            overrides,
            name="补全测试",
            partner_id="302",
            scene="",
            race="火",
            level="",
            category="",
            mark=False,
            note="更新备注",
            editable_fields=allowed,
        )
        self.assertTrue(changed)
        row = apply_builtin_overrides(base, overrides)["partners"][0]
        self.assertEqual(row["id"], "302")
        self.assertEqual(row["race"], "火")
        self.assertEqual(row["note"], "更新备注")


if __name__ == "__main__":
    unittest.main()
