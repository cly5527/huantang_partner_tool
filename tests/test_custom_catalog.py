import unittest

from app.repository import (
    catalog_contains_partner,
    merge_catalog,
    upsert_custom_partner,
)


class CustomCatalogTests(unittest.TestCase):
    def test_new_partner_enters_merged_catalog_once(self):
        builtin = {"partners": [{"name": "内置伙伴", "race": "火"}], "growthRows": []}
        custom, created, changed = upsert_custom_partner([], name="后续新伙伴", race="雷")
        self.assertTrue(created)
        self.assertTrue(changed)
        merged = merge_catalog(builtin, custom)
        names = [row["name"] for row in merged["partners"]]
        self.assertEqual(names, ["内置伙伴", "后续新伙伴"])
        self.assertEqual(merged["partners"][-1]["category"], "用户新增")
        self.assertEqual(merged["partners"][-1]["source"], "custom")

    def test_repeated_save_does_not_duplicate_custom_catalog_entry(self):
        custom, _created, _changed = upsert_custom_partner([], name="后续新伙伴", race="未确认")
        custom, created, changed = upsert_custom_partner(custom, name="后续新伙伴", race="雷")
        self.assertFalse(created)
        self.assertTrue(changed)
        self.assertEqual(len(custom), 1)
        self.assertEqual(custom[0]["race"], "雷")

    def test_builtin_partner_is_not_overridden_when_merged(self):
        builtin = {"partners": [{"name": "赤炼蛇", "race": "雷"}], "growthRows": []}
        custom, _created, _changed = upsert_custom_partner([], name="赤炼蛇", race="火")
        merged = merge_catalog(builtin, custom)
        self.assertEqual(len(merged["partners"]), 1)
        self.assertTrue(catalog_contains_partner(merged, "赤炼蛇"))
        self.assertEqual(merged["partners"][0]["race"], "雷")


if __name__ == "__main__":
    unittest.main()
