import unittest

from app.name_search import build_partner_name_options, display_partner_name, option_matches, pinyin_initials, row_matches


class NameSearchTests(unittest.TestCase):
    def test_display_name_removes_trailing_location(self):
        self.assertEqual(display_partner_name("幽幽熊（长安）"), "幽幽熊")
        self.assertEqual(display_partner_name("赤练蟒（申时）（活动）"), "赤练蟒")

    def test_builtin_initials(self):
        self.assertEqual(pinyin_initials("赤炼蛇"), "cls")

    def test_custom_name_initials_are_generated_correctly(self):
        # “炼”在旧版 GBK 边界表里被错误算成 k；这里验证动态首字母。
        self.assertEqual(pinyin_initials("炼火灵"), "lhl")
        custom = {"name": "炼火灵", "race": "火", "source": "custom"}
        self.assertTrue(row_matches(custom, "lhl"))
        option = build_partner_name_options([custom])[0]
        self.assertTrue(option_matches(option, "lh"))

    def test_manual_custom_initials_can_override_special_reading(self):
        custom = {"name": "重明鸟", "race": "火", "initials": "cmn", "source": "custom"}
        option = build_partner_name_options([custom])[0]
        self.assertTrue(option_matches(option, "cmn"))


if __name__ == "__main__":
    unittest.main()
