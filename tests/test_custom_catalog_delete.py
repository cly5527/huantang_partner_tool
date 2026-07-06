import unittest

from app.repository import delete_custom_partner, upsert_custom_partner


class CustomCatalogDeleteTests(unittest.TestCase):
    def test_custom_partner_can_be_deleted(self):
        rows, created, _changed = upsert_custom_partner([], name="炼火灵", race="火")
        self.assertTrue(created)
        rows, removed = delete_custom_partner(rows, name="炼火灵")
        self.assertTrue(removed)
        self.assertEqual(rows, [])

    def test_missing_custom_partner_is_not_removed(self):
        rows, removed = delete_custom_partner([], name="不存在")
        self.assertFalse(removed)
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()

from app.repository import migrate_observations_to_custom_catalog


class CustomCatalogTombstoneTests(unittest.TestCase):
    def test_deleted_catalog_record_is_not_migrated_back(self):
        custom, changed = migrate_observations_to_custom_catalog(
            builtin_catalog={"partners": [], "growthRows": []},
            custom_rows=[],
            observations=[{"name": "炼火灵", "race": "火", "catalog_deleted": True}],
        )
        self.assertFalse(changed)
        self.assertEqual(custom, [])
