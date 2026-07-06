import unittest

from app.repository import catalog_contains_partner, load_catalog


class CatalogSaveGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog()

    def test_catalog_partner_is_detected_by_pure_name(self):
        self.assertTrue(catalog_contains_partner(self.catalog, "赤炼蛇"))
        self.assertTrue(catalog_contains_partner(self.catalog, "幽幽熊"))
        self.assertTrue(catalog_contains_partner(self.catalog, "幽幽熊（长安）"))

    def test_unknown_partner_is_not_detected(self):
        self.assertFalse(catalog_contains_partner(self.catalog, "测试图鉴外伙伴"))


if __name__ == "__main__":
    unittest.main()
