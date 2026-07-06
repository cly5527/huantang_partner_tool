import unittest

from app.name_search import row_matches
from app.repository import merge_catalog, update_custom_partner, upsert_custom_partner


class CustomCatalogEditTests(unittest.TestCase):
    def test_custom_partner_can_update_basic_info_and_remain_searchable(self):
        custom, created, _changed = upsert_custom_partner([], name="后续新伙伴", race="雷")
        self.assertTrue(created)
        custom, changed = update_custom_partner(
            custom,
            name="后续新伙伴",
            partner_id="999",
            scene="新地图",
            race="雷",
            level="18",
            category="活动兑换",
            mark=True,
            note="后续版本新增，已补全基础资料。",
        )
        self.assertTrue(changed)
        row = custom[0]
        self.assertEqual(row["scene"], "新地图")
        self.assertEqual(row["level"], "18")
        self.assertEqual(row["category"], "活动兑换")
        self.assertEqual(row["mark"], "稀有")
        self.assertTrue(row_matches(row, "hxxhb"))
        merged = merge_catalog({"partners": [], "growthRows": []}, custom)
        self.assertEqual(merged["partners"][0]["scene"], "新地图")

    def test_cannot_edit_missing_custom_partner(self):
        with self.assertRaises(KeyError):
            update_custom_partner(
                [],
                name="不存在",
                partner_id="",
                scene="",
                race="未确认",
                level="",
                category="",
                mark=False,
                note="",
            )

    def test_edit_keeps_legacy_initials_when_ui_does_not_submit_them(self):
        custom, _created, _changed = upsert_custom_partner([], name="后续新伙伴", race="雷")
        custom[0]["initials"] = "oldalias"
        custom, changed = update_custom_partner(
            custom,
            name="后续新伙伴",
            partner_id="101",
            scene="新场景",
            race="雷",
            level="20",
            category="用户新增",
            mark=False,
            note="只修改基础资料。",
        )
        self.assertTrue(changed)
        self.assertEqual(custom[0]["initials"], "oldalias")


if __name__ == "__main__":
    unittest.main()
